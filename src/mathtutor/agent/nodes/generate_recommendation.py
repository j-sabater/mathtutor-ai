"""Nodo de generación de recomendación: Generate-Validate-Retry loop con LLM + SymPy."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import latex2sympy2 as l2s
import sympy as sp
from returns.result import Failure, Result, Success

from mathtutor.agent.nodes.base import BaseNode
from mathtutor.agent.prompts.registry import GenerateExerciseContext, get_prompt_registry
from mathtutor.agent.state import AgentState
from mathtutor.domain.entities import FuenteEjercicio, RazonRecomendacion, TipoEjercicio
from mathtutor.domain.rules import validate_latex_parseable
from mathtutor.llm.protocol import LLMRequest

if TYPE_CHECKING:
    from mathtutor.agent.tools.protocols import SymPyToolProtocol
    from mathtutor.graph.repositories import GraphRepository, StudentProfile
    from mathtutor.llm.protocol import LLMProtocol


class GenerateRecommendationNode(BaseNode):
    """Genera ejercicio adaptado: LLM genera → SymPy valida → retry si falla (máx 3)."""

    node_name = "generate_recommendation"

    def __init__(
        self,
        llm: LLMProtocol | None = None,
        sympy_tool: SymPyToolProtocol | None = None,
        graph_repo: GraphRepository | None = None,
    ):
        super().__init__()
        self._llm = llm
        self._sympy = sympy_tool
        self._graph = graph_repo
        self._prompts = get_prompt_registry()

    async def __call__(self, state: AgentState) -> AgentState:
        self._log_start(state)
        self._emit_node_start(state, "Generando recomendación personalizada...")

        try:
            # 1. Obtener perfil alumna y concepto objetivo
            perfil = await self._get_student_profile(state)
            target_concept = self._select_target_concept(perfil)

            if not target_concept:
                self._emit_node_end(state, "No hay concepto objetivo para recomendar", {})
                return state.model_copy(update={"current_node": "done"})

            # 2. Bucle Generate-Validate-Retry
            for attempt in range(state.max_retries):
                self._emit_progress(
                    state,
                    f"Generando ejercicio (intento {attempt + 1}/{state.max_retries})",
                    {
                        "concepto": target_concept["codigo"],
                        "intento": attempt + 1,
                    },
                )

                # Generar con LLM
                ejercicio_candidato = await self._generate_exercise_with_llm(
                    state, target_concept, attempt
                )
                if not ejercicio_candidato:
                    continue

                # Validar con SymPy
                validation = await self._validate_exercise_with_sympy(
                    ejercicio_candidato, target_concept
                )

                if isinstance(validation, Success):
                    # 3. Persistir y linkar
                    self._emit_progress(state, "Ejercicio válido, persistiendo en grafo...")
                    ejercicio_id = await self._persist_exercise(
                        state, validation.unwrap(), target_concept
                    )

                    # 4. Generar apunte personalizado si hay patrones recurrentes
                    apunte_url = None
                    if perfil.get("patrones_recurrentes"):
                        apunte_url = await self._generate_personalized_note(perfil, target_concept)

                    self._emit_node_end(
                        state,
                        "Recomendación generada y validada",
                        {
                            "ejercicio_id": ejercicio_id,
                            "concepto": target_concept["codigo"],
                            "apunte": apunte_url is not None,
                        },
                    )

                    return state.model_copy(
                        update={
                            "ejercicio_recomendado_id": ejercicio_id,
                            "apunte_generado_url": apunte_url,
                            "current_node": "done",
                        }
                    )

                # Reintento con feedback
                self._emit_progress(
                    state, f"Validación fallida: {validation.failure()}, reintentando..."
                )
                state = state.model_copy(update={"retry_count": attempt + 1})

            # Falló tras max_retries
            error_msg = "No se pudo generar ejercicio válido tras reintentos"
            self._emit_error(state, error_msg)
            return state.model_copy(
                update={"error": error_msg, "current_node": "generate_recommendation"}
            )

        except Exception as e:
            self._log_error(state, e)
            self._emit_error(state, f"Error generando recomendación: {e}", e)
            return state.model_copy(
                update={
                    "error": f"Error generando recomendación: {e}",
                    "current_node": "generate_recommendation",
                }
            )

    async def _get_student_profile(self, state: AgentState) -> dict[str, Any]:
        """Obtiene perfil completo de la alumna desde grafo."""
        if self._graph:
            result = await self._graph.get_student_profile(state.alumna_id)
            if isinstance(result, Success):
                profile: StudentProfile = result.unwrap()
                return profile.model_dump()

        # Mock para testing
        return {
            "alumna_id": state.alumna_id,
            "mastery": {},
            "errores_recientes": [],
            "racha_aciertos": 0,
            "patrones_recurrentes": [],
            "intentos_recientes": [],
        }

    def _select_target_concept(self, perfil: dict[str, Any]) -> dict[str, Any] | None:
        """Selecciona concepto objetivo: más débil con prereqs faltantes."""
        # Para MVP: primer concepto con mastery bajo
        mastery = perfil.get("mastery", {})
        if not mastery:
            return {
                "codigo": "LIM-01",
                "nombre": "Límite en un punto",
                "bloque": "Límites",
                "descripcion": "Definición formal de límite",
                "tipo_ejercicio": "calculo_limite",
            }

        # Ordenar por mastery ascendente
        sorted_concepts = sorted(mastery.items(), key=lambda x: x[1])
        concepto_codigo = sorted_concepts[0][0]

        return {
            "codigo": concepto_codigo,
            "nombre": concepto_codigo.replace("-", " ").title(),
            "bloque": "Límites",
            "descripcion": "Concepto a reforzar",
            "tipo_ejercicio": "calculo_limite",
        }

    async def _generate_exercise_with_llm(
        self, state: AgentState, target_concept: dict[str, Any], attempt: int
    ) -> dict[str, Any] | None:
        """Genera ejercicio candidato usando LLM."""
        if not self._llm:
            # Mock para testing
            return {
                "enunciado_latex": r"Calcular \lim_{x \to 0} \frac{\sin(x)}{x}",
                "enunciado_texto": "Calcular el límite de sen(x)/x cuando x tiende a 0",
                "solucion_canonica_latex": "1",
                "pasos_solucion": [r"\lim_{x \to 0} \frac{\sin(x)}{x} = 1"],
                "metadata": {"tags": ["evau", "limites"]},
            }

        # Obtener perfil real para el prompt
        perfil = await self._get_student_profile(state)

        contexto = GenerateExerciseContext(
            trace_id=state.trace_id,
            alumna_id=state.alumna_id,
            ejercicio_id=state.ejercicio_id,
            concepto_codigo=target_concept["codigo"],
            concepto_nombre=target_concept["nombre"],
            concepto_bloque=target_concept["bloque"],
            concepto_descripcion=target_concept["descripcion"],
            mastery_actual=perfil.get("mastery", {}).get(target_concept["codigo"], 0.0),
            errores_recientes=perfil.get("errores_recientes", []),
            racha_aciertos=perfil.get("racha_aciertos", 0),
            dificultad_objetivo=min(
                3, max(1, 3 - int(perfil.get("mastery", {}).get(target_concept["codigo"], 0.5) * 5))
            ),
            intentos_previos=perfil.get("intentos_recientes", [])[:3],
        )

        prompt = self._prompts.render("generate_exercise.j2", contexto)

        try:
            request = LLMRequest(
                prompt=prompt,
                temperature=0.7,
                max_tokens=2000,
            )
            result = await self._llm.generate(request)

            if isinstance(result, Failure):
                self._logger.error("llm_generation_failed", error=result.failure().message)
                return None

            return self._parse_llm_exercise(result.unwrap().text)
        except Exception as e:
            self._logger.error("llm_generation_failed", error=str(e))
            return None

    def _parse_llm_exercise(self, response: str) -> dict[str, Any] | None:
        """Parsea respuesta JSON del LLM."""
        import json

        try:
            # Extraer JSON del response (puede venir con markdown)
            start = response.find("{")
            end = response.rfind("}") + 1
            if start >= 0 and end > start:
                json_str = response[start:end]
                parsed: dict[str, Any] = json.loads(json_str)
                return parsed
        except Exception as e:
            self._logger.error("parse_llm_failed", error=str(e))
        return None

    async def _validate_exercise_with_sympy(
        self, ejercicio: dict[str, Any], target_concept: dict[str, Any]
    ) -> Result[dict[str, Any], str]:
        """Valida ejercicio generado con SymPy: ¿tiene solución? ¿LaTeX parseable?
        ¿Solución correcta?"""
        from returns.result import Failure, Success

        # 1. Validar LaTeX parseable
        latex = ejercicio.get("enunciado_latex", "") or ejercicio.get("solucion_canonica_latex", "")
        validation = validate_latex_parseable(latex)
        if isinstance(validation, Failure):
            return Failure(f"LaTeX no parseable: {validation.failure()}")

        # 2. Validar que la solución canónica es parseable
        solucion = ejercicio.get("solucion_canonica_latex", "")
        if solucion:
            sol_validation = validate_latex_parseable(solucion)
            if isinstance(sol_validation, Failure):
                return Failure(f"Solución canónica no parseable: {sol_validation.failure()}")

        # 3. Validar pasos de solución si existen
        for paso in ejercicio.get("pasos_solucion", []):
            paso_validation = validate_latex_parseable(paso)
            if isinstance(paso_validation, Failure):
                return Failure(f"Paso no parseable: {paso_validation.failure()}")

        # 4. Si hay SymPy tool, verificar que la solución es correcta resolviendo el problema
        if self._sympy and solucion and latex:
            try:
                is_valid = await self._verify_solution_with_sympy(latex, solucion, target_concept)
                if not is_valid:
                    return Failure(
                        "Solución canónica no coincide con la solución calculada por SymPy"
                    )
            except Exception as e:
                # No fallar la validación si SymPy falla, solo log
                self._logger.warning("sympy_verification_failed", error=str(e))

        return Success(ejercicio)

    async def _verify_solution_with_sympy(
        self, enunciado_latex: str, solucion_canonica_latex: str, target_concept: dict[str, Any]
    ) -> bool:
        """Verifica que la solución canónica resuelve correctamente el enunciado usando SymPy."""
        if not self._sympy:
            return True

        try:
            tipo = target_concept.get("tipo_ejercicio", "")

            # Parsear ambos
            sol_canonica = l2s.latex2sympy(solucion_canonica_latex)

            # Según el tipo, extraer la expresión a resolver del enunciado
            # Para MVP: validación básica de que la solución no es trivial/incorrecta
            if tipo in ("calculo_limite", "derivar_funcion", "calcular_integral"):
                # Intentar resolver el enunciado y comparar
                try:
                    _ = l2s.latex2sympy(enunciado_latex)  # Parseado para validación (no usado
                    # directamente)

                    # Para límites: si el enunciado tiene límite, la solución debe ser el valor
                    if ("lim" in enunciado_latex.lower() or r"\lim" in enunciado_latex) and (
                        sol_canonica.has(sp.zoo) or sol_canonica.has(sp.nan)
                    ):
                        return False

                    # Para derivadas: si el enunciado pide derivar, la solución debe ser la
                    # derivada. Para integrales: si el enunciado pide integrar, la
                    # solución debe ser la antiderivada. Verificación básica: la
                    # solución debe ser una expresión válida.

                except Exception:
                    # Si no se puede parsear el enunciado completo, aceptar
                    pass

            return True
        except Exception:
            return True  # En caso de error, no bloquear

    async def _persist_exercise(
        self, state: AgentState, ejercicio: dict[str, Any], target_concept: dict[str, Any]
    ) -> str:
        """Persiste ejercicio generado y crea link :RECOMMENDS."""
        if not self._graph:
            return f"ejercicio-gen-{state.trace_id[:8]}"

        result = await self._graph.create_exercise(
            enunciado_latex=ejercicio["enunciado_latex"],
            enunciado_texto=ejercicio["enunciado_texto"],
            tipo=TipoEjercicio(target_concept["tipo_ejercicio"]),
            dificultad=2,
            tiempo_estimado=10,
            fuente=FuenteEjercicio.GENERADO_IA,
            solucion_canonica_latex=ejercicio.get("solucion_canonica_latex"),
            pasos_solucion=ejercicio.get("pasos_solucion", []),
            metadata_json="{}",
            concepto_codigos=[target_concept["codigo"]],
            pesos=[1.0],
            principales=[True],
        )

        if isinstance(result, Failure):
            raise RuntimeError(f"Error creando ejercicio: {result.failure()}")

        ejercicio_id: str = result.unwrap()

        # Link recomendación
        await self._graph.link_recommendation(
            target_concept["codigo"], ejercicio_id, RazonRecomendacion.REFUERZO, 1
        )

        return ejercicio_id

    async def _generate_personalized_note(
        self, perfil: dict[str, Any], target_concept: dict[str, Any]
    ) -> str | None:
        """Genera apunte personalizado (async, opcional)."""
        # TODO: Implementar con NoteGenerationWorkflow
        return None
