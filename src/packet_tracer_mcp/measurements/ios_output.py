"""Read IOS terminal output without inferring changes to the device."""

from __future__ import annotations

import re


def normalize_terminal_output(value: str) -> str:
    """Normalize line endings and terminal control bytes for parsing."""
    return (
        re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", value)
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )


# Syslog de IOS: `%FACILITY-severidad-MNEMONICO:`. Un `no shutdown` correcto
# devuelve `%LINK-5-CHANGED: ...`, y leer ese `%` como error daria por
# rechazado un comando que si se aplico.
_IOS_SYSLOG = re.compile(r"(?m)^\s*%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:")


def is_ios_syslog(line: str) -> bool:
    """`%FACILITY-severidad-MNEMONICO:` es ruido asincrono, no una respuesta.

    Expuesto porque un consumidor que decide si ALGO respondio necesita la misma
    definicion que usa el clasificador de rechazos. Reimplementarla mas debil
    fue un defecto real: un `%LINEPROTO-5-UPDOWN` contado como respuesta
    convierte dos silencios en una equivalencia.
    """
    return bool(_IOS_SYSLOG.match(line))


# Rechazos de IOS. No todos dicen "% Invalid input": medido en PT 9.0.1.0858,
# `duplex half` sobre un Gigabit en autonegociacion responde
# "%Duplex cannot be set to half when speed autonegotiation subset contains
# 1Gbps", que es un rechazo con otra forma. Clasificar por "% Invalid" habria
# dado ese comando por aceptado.
def ios_rejection_reason(value: str) -> str | None:
    """Devuelve el texto del rechazo, o None si IOS no rechazo nada.

    Solo distingue rechazo de no-rechazo. Que un comando no sea rechazado no
    prueba que haya surtido efecto: eso se decide releyendo, no leyendo el eco.
    """
    for line in normalize_terminal_output(value).splitlines():
        if not line.lstrip().startswith("%"):
            continue
        if _IOS_SYSLOG.match(line):
            continue
        stripped = line.strip()
        if stripped != "%":
            return stripped
    return None
