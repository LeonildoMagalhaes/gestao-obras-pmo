LISTA_UFS = [
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO",
    "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI",
    "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"
]

LISTA_MODALIDADES = [
    "Termo de Compromisso",
    "Convênio",
    "PUC",
    "Outro"
]

LISTA_SITUACOES = [
    "Em preparação / contratação",
    "Em execução",
    "Concluindo",
    "Concluído",
    "Paralisado",
    "Cancelado"
]


def calcular_nivel(modalidade: str, valor_repasse: float | None) -> str:
    """Calcula automaticamente o nível conforme a Portaria Conjunta nº 32/2024."""
    if modalidade != "Termo de Compromisso" or valor_repasse is None:
        return "Não se aplica"

    if valor_repasse <= 1_500_000:
        return "Nível I"
    elif valor_repasse <= 5_000_000:
        return "Nível II"
    elif valor_repasse <= 20_000_000:
        return "Nível III"
    else:
        return "Nível IV"
