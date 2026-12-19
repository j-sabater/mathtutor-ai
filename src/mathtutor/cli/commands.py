"""Comandos CLI administrativos (Typer)."""

from __future__ import annotations

import asyncio
from typing import Literal

import typer
from rich.console import Console
from rich.table import Table

from mathtutor.core.config import settings
from mathtutor.core.logging import get_logger, setup_logging
from mathtutor.graph.session import close_neo4j, get_session_manager, init_neo4j

app = typer.Typer(name="mathtutor", help="MathTutor-AI CLI administrativo")
llm_app = typer.Typer(name="llm", help="Modelos de lenguaje (NVIDIA / LM Studio)")
app.add_typer(llm_app, name="llm")
console = Console()
logger = get_logger(__name__)


@app.callback()
def callback(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Logging verbose"),
) -> None:
    """Configura logging global."""
    setup_logging()
    if verbose:
        import logging

        logging.getLogger().setLevel(logging.DEBUG)


@app.command()
def version() -> None:
    """Muestra versión de la aplicación."""
    from mathtutor import __version__

    console.print(f"[bold cyan]MathTutor-AI[/bold cyan] v{__version__}")


@app.command()
def config() -> None:
    """Muestra configuración actual (sin secrets)."""
    table = Table(title="Configuración MathTutor-AI")
    table.add_column("Parámetro", style="cyan")
    table.add_column("Valor", style="green")

    config_dict = settings.model_dump()
    # Ocultar secrets
    for key in ["nvidia_api_key", "neo4j_password"]:
        if key in config_dict:
            config_dict[key] = "***"

    for key, value in config_dict.items():
        table.add_row(key, str(value))

    console.print(table)


@app.command()
def check_db() -> None:
    """Verifica conectividad con Neo4j."""

    async def _check() -> None:
        await init_neo4j()
        manager = get_session_manager()
        try:
            result = await manager.execute_query("RETURN 1 AS test")
            console.print(f"[green]✓ Neo4j conectado:[/green] {result}")
        except Exception as e:
            console.print(f"[red]✗ Error conectando a Neo4j:[/red] {e}")
        finally:
            await close_neo4j()

    asyncio.run(_check())


@app.command()
def seed() -> None:
    """Puebla la BD con el currículo base de Mate II (idempotente).

    Conceptos, prerrequisitos, ejercicios semilla y la alumna por defecto, en una
    única transacción (Spec 02 §4.3, ``SeedCurriculumWorkflow``).
    """

    async def _seed() -> None:
        from neo4j import AsyncTransaction
        from returns.result import Failure

        from mathtutor.graph.curriculum_repository import Neo4jCurriculumRepository
        from mathtutor.graph.seed import seed_curriculum

        await init_neo4j()
        manager = get_session_manager()

        async def _work(tx: AsyncTransaction) -> None:
            result = await seed_curriculum(Neo4jCurriculumRepository.from_transaction(tx))
            if isinstance(result, Failure):
                # Lanzar provoca el rollback de la transacción completa.
                raise RuntimeError(result.failure().message)
            summary = result.unwrap()
            console.print(
                f"[green]✓ Conceptos:[/green] {summary.conceptos}  "
                f"[green]Prerrequisitos:[/green] {summary.prerrequisitos}  "
                f"[green]Ejercicios:[/green] {summary.ejercicios}  "
                f"[green]Usuarios:[/green] {summary.usuarios}"
            )

        try:
            await manager.execute_write_tx(_work)
            console.print("[bold green]✓ Seed completado exitosamente[/bold green]")
        except Exception as e:
            console.print(f"[red]✗ Error en seed:[/red] {e}")
            raise typer.Exit(code=1) from e
        finally:
            await close_neo4j()

    asyncio.run(_seed())


@app.command()
def migrate(
    version: str | None = typer.Argument(None, help="Versión target (omitir para todas)"),
) -> None:
    """Ejecuta migraciones de esquema Neo4j (Cypher versionado)."""

    async def _migrate() -> None:
        from returns.result import Failure

        from mathtutor.graph.migrations import DEFAULT_MIGRATIONS_DIR, apply_migrations

        await init_neo4j()
        try:
            result = await apply_migrations(
                get_session_manager().driver,
                settings.neo4j_database,
                DEFAULT_MIGRATIONS_DIR,
                target=version,
            )
        finally:
            await close_neo4j()
        if isinstance(result, Failure):
            console.print(f"[red]✗ Error en migración:[/red] {result.failure().message}")
            raise typer.Exit(code=1)
        applied = result.unwrap()
        if applied:
            console.print(f"[green]✓ Migraciones aplicadas:[/green] {', '.join(applied)}")
        else:
            console.print("[green]✓ Esquema al día (nada que aplicar)[/green]")

    asyncio.run(_migrate())


@app.command()
def chat(
    conversacion: str | None = typer.Option(
        None, "--conversacion", help="Id de una conversación existente (omitir para crear una)"
    ),
) -> None:
    """Chat interactivo con el tutor IA (mismos servicios que la API)."""
    from mathtutor.agent.wiring import build_v2_services
    from mathtutor.cli.chat import run_chat

    async def _read() -> str | None:
        try:
            return await asyncio.to_thread(input, "> ")
        except EOFError:
            return None

    async def _chat() -> int:
        from mathtutor.core.user_config import effective_settings

        async with build_v2_services(effective_settings(settings)) as services:
            return await run_chat(services, conversacion, _read)

    try:
        code = asyncio.run(_chat())
    except RuntimeError as exc:
        console.print(f"[red]✗ No se pudo iniciar el chat:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    if code:
        raise typer.Exit(code=code)


@llm_app.command("models")
def llm_models() -> None:
    """Lista los modelos (``GET /models``) del proveedor configurado."""
    import httpx

    nvidia = settings.llm_provider == "nvidia"
    base_url = settings.nvidia_base_url if nvidia else settings.lmstudio_base_url
    headers = {}
    key = settings.nvidia_api_key.get_secret_value() if nvidia else ""
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        response = httpx.get(f"{base_url.rstrip('/')}/models", headers=headers, timeout=15.0)
        response.raise_for_status()
        ids = sorted(str(m["id"]) for m in response.json().get("data", []))
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        console.print(f"[red]✗ No se pudo listar modelos de {settings.llm_provider}:[/red] {exc}")
        raise typer.Exit(code=1) from exc
    for model_id in ids:
        console.print(model_id)


@llm_app.command("probe")
def llm_probe(
    provider: str | None = typer.Option(None, "--provider", help="nvidia | lmstudio"),
    model: str | None = typer.Option(None, "--model", help="Identificador del modelo"),
) -> None:
    """Sondea las capacidades de un modelo (herramientas, json_schema, visión, contexto)."""
    from returns.result import Failure

    from mathtutor.llm.agent_factory import AgentLLMFactory, ModelRef

    chosen: Literal["nvidia", "lmstudio"]
    if provider is None:
        chosen = settings.llm_provider
    elif provider == "nvidia":
        chosen = "nvidia"
    elif provider == "lmstudio":
        chosen = "lmstudio"
    else:
        console.print("[red]✗ --provider debe ser nvidia o lmstudio[/red]")
        raise typer.Exit(code=1)
    model_id = model or settings.llm_model_chat
    if not model_id:
        console.print("[red]✗ Indica --model o configura LLM_MODEL_CHAT[/red]")
        raise typer.Exit(code=1)
    ref = ModelRef(provider=chosen, model=model_id)

    async def _probe() -> None:
        factory = AgentLLMFactory(settings)
        try:
            result = await factory.with_models(chat=ref).probe("chat")
        finally:
            await factory.aclose()
        if isinstance(result, Failure):
            console.print(f"[red]✗ {result.failure().code}:[/red] {result.failure().message}")
            raise typer.Exit(code=1)
        caps = result.unwrap()
        table = Table(title=f"Capacidades de {chosen}/{model_id}")
        table.add_column("Capacidad", style="cyan")
        table.add_column("Valor", style="green")
        table.add_row("tools", str(caps.tools))
        table.add_row("json_schema", str(caps.json_schema))
        table.add_row("vision", str(caps.vision))
        table.add_row("context_tokens", str(caps.context_tokens))
        console.print(table)

    asyncio.run(_probe())


if __name__ == "__main__":
    app()
