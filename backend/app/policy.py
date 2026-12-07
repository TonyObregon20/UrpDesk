from backend.app.schemas import Priority, TicketClassification


def requires_physical_inspection(description: str) -> bool:
    normalized = description.casefold()
    physical_indicators = (
        "pantalla rota",
        "monitor roto",
        "daño fisico",
        "daño físico",
        "humo",
        "olor a quemado",
        "chispas",
        "cable pelado",
        "cable expuesto",
        "liquido derramado",
        "líquido derramado",
    )
    return any(indicator in normalized for indicator in physical_indicators)


def requires_sensitive_review(description: str) -> bool:
    normalized = description.casefold()
    sensitive_indicators = (
        "restablecer contraseña",
        "cambiar contraseña",
        "desbloquear cuenta",
        "liberar cuenta",
        "cambiar permisos",
        "modificar permisos",
        "cambiar nota",
        "modificar nota",
        "reinstalar software",
        "instalar software",
    )
    return any(indicator in normalized for indicator in sensitive_indicators)


def determine_priority(classification: TicketClassification) -> tuple[Priority, str]:
    if classification.afecta_varios_equipos:
        return (
            Priority.CRITICA,
            "Regla: el reporte indica varios equipos afectados.",
        )
    if classification.bloquea_trabajo:
        if classification.actividad_academica_en_curso:
            return (
                Priority.ALTA,
                "Regla: el problema bloquea trabajo durante una actividad académica.",
            )
        return Priority.ALTA, "Regla: el problema bloquea el trabajo reportado."
    return Priority.BAJA, "Regla: no se reporta bloqueo importante del trabajo."
