"""Texts of the watch chat for the ``pt-BR`` locale (issue #207).

Placeholders in braces are filled with ``str.format``: only these constants are parsed, so a
subscriber's text inserted as a value is never interpreted again.
"""

from __future__ import annotations

__all__ = ["PT_BR_CHAT"]


class PT_BR_CHAT:  # noqa: N801 - a namespace of constants, named like the alert catalog
    HELP = (
        "Eu aviso você, só aqui neste chat, quando aparecer uma oferta do que você procura.\n\n"
        "/novo: criar um alerta passo a passo\n"
        '/novo tênis "air force" branco; sem: infantil; até: 450: criar de uma vez\n'
        "/alertas: ver, pausar, editar ou excluir os seus alertas\n"
        "/editar N, /pausar N, /retomar N, /excluir N: agir no alerta N da lista\n"
        "/mensagem N: mudar o texto do aviso do alerta N\n"
        "/cancelar: descartar o que está pela metade\n"
        "/parar: parar de receber avisos (os alertas ficam guardados)"
    )
    MENU_NEW = "Novo alerta"
    MENU_LIST = "Meus alertas"
    MENU_BACK = "Voltar"
    CANCEL = "Cancelar"
    SAVE = "Salvar"
    DELETE = "Excluir"
    PAUSE = "Pausar"
    RESUME = "Retomar"
    EDIT = "Editar"
    MESSAGE = "Mensagem"
    NONE_EXCLUDED = "Nenhuma"
    NO_CEILING = "Sem preço máximo"
    DEFAULT_TEMPLATE = "Restaurar padrão"
    EDIT_WORDS = "Palavras"
    EDIT_EXCLUDED = "Ignorar"
    EDIT_CEILING = "Preço máximo"
    EDIT_NAME = "Nome"

    ASK_WORDS = (
        "O que você quer acompanhar? Mande as palavras que precisam estar no título da oferta, "
        'por exemplo: tênis branco 42. Para uma expressão exata, use aspas: "air force".'
    )
    ASK_EXCLUDED = (
        "Alguma palavra que descarta a oferta? Por exemplo: infantil usado. "
        "Se não tiver, toque em Nenhuma."
    )
    ASK_CEILING = (
        "Até quanto você pagaria? Por exemplo: 450 ou 1.299,90. "
        "Se não quiser limite, toque em Sem preço máximo."
    )
    ASK_NAME = "Qual nome você quer dar a este alerta? (até {limit} caracteres)"
    ASK_TEMPLATE = (
        "Mande o texto do aviso. Você pode usar os campos {fields}. "
        "Para escrever uma chave, use {{{{ ou }}}}.\n\nTexto atual:\n{current}"
    )
    CURRENT_DEFAULT = "(padrão) {line}"

    SUMMARY_CREATE = "Confira antes de salvar:"
    SUMMARY_EDIT = "Confira a edição de “{name}”:"
    SUMMARY_DELETE = "Excluir o alerta “{name}”? Não dá para desfazer."
    SUMMARY_TEMPLATE = "Prévia do aviso de “{name}”, com uma oferta de exemplo:\n\n{preview}"
    SUMMARY_DEFAULT_TEMPLATE = (
        "Voltar ao aviso padrão de “{name}”? Prévia com uma oferta de exemplo:\n\n{preview}"
    )
    ONLY_YOU = "O aviso chega só para você, neste chat."
    SUGGESTIONS = (
        "Parecidos que costumam entrar em promoção "
        "(toque para incluir; nada entra sem o seu toque):"
    )
    SUGGESTION_ON = "✓ {label}"
    SUGGESTION_OFF = "+ {label}"

    FIELD_NAME = "Nome: {value}"
    FIELD_WORDS = "Precisa ter: {value}"
    FIELD_EXCLUDED = "Ignorar se tiver: {value}"
    FIELD_CEILING = "Preço máximo: {value}"
    FIELD_NICHES = "Nichos: {value}"
    FIELD_RETAILERS = "Lojas: {value}"
    FIELD_STATUS = "Situação: {value}"
    FIELD_MESSAGE = "Aviso: {value}"
    EMPTY = "nada"
    NO_LIMIT = "sem limite"
    ACTIVE = "ativo"
    PAUSED = "pausado"
    MESSAGE_DEFAULT = "padrão"
    MESSAGE_CUSTOM = "personalizado"

    LIST_HEADER = "Seus alertas:"
    LIST_ITEM = "{position}. {name} ({status})"
    LIST_MORE = "e mais {count}."
    LIST_EMPTY = "Você ainda não tem alertas. Toque em Novo alerta para criar o primeiro."

    SAVED = "Salvo."
    EDITED = "Alteração salva."
    DELETED = "Alerta excluído."
    PAUSED_NOW = "Alerta pausado: você não recebe avisos dele até retomar."
    RESUMED_NOW = "Alerta retomado."
    ALREADY_SAVED = "Isso já estava salvo."
    ALREADY_DELETED = "Esse alerta já tinha sido excluído."
    CANCELLED = "Cancelado. Nada foi salvo."
    NOTHING_TO_CANCEL = "Não há nada pela metade."

    EXPIRED = "Este botão expirou. Comece de novo com /novo ou /alertas."
    STALE_WATCH = "Este alerta mudou desde que você abriu esta mensagem. Esta é a versão atual:"
    NOT_FOUND = "Não achei esse alerta. Veja a lista atual em /alertas."
    BAD_POSITION = "Não há alerta número {position}. Veja os números em /alertas."
    NEEDS_POSITION = "Diga o número do alerta, por exemplo: /{command} 1. Veja em /alertas."
    SUGGESTIONS_FAILED = (
        "Não consegui aplicar as variantes escolhidas. Nada foi salvo; "
        "tente de novo ou crie o alerta sem as sugestões."
    )
    FAMILY_LIMIT = (
        "Você já acompanha 3 famílias. Use /lista e exclua um alerta para liberar uma vaga."
    )
    BUSY = "Não consegui salvar agora. Nada mudou; tente de novo em alguns segundos."
    UNKNOWN_COMMAND = "Não conheço esse comando."

    BAD_WORDS = (
        "Preciso de pelo menos uma palavra com letras ou números, por exemplo: tênis branco."
    )
    TOO_MANY = "Use no máximo {limit} palavras ou expressões."
    TOO_LONG = "Cada palavra ou expressão pode ter até {limit} caracteres."
    BAD_NAME = "O nome precisa ter de 1 a {limit} caracteres."
    BAD_CEILING = "Não entendi o preço. Escreva só o valor, por exemplo: 450 ou 1.299,90."
    BAD_QUICK = (
        "Não entendi “{part}”. Use: palavras; sem: palavras; até: preço; nome: texto. "
        "Para limpar um campo na edição: sem: - ou até: -."
    )
    BAD_DRAFT = "Não consegui montar o alerta com isso. Confira as palavras, o nome e o preço."
    BAD_TEMPLATE = (
        "Não dá para usar esse texto. Use só os campos {fields}, sem outros nomes entre chaves; "
        "para escrever uma chave, use {{{{ ou }}}}. Até {length} caracteres em {lines} linhas."
    )

    # -- pilot entry (ADR 0086) --------------------------------------------------------------
    INVITE_NEEDED = (
        "Os alertas do Uirasu estão em teste fechado. Para entrar, pegue o código de convite "
        "no canal do Uirasu e mande aqui: /start seguido do código (por exemplo, /start ABC123)."
    )
    INVITE_INVALID = (
        "Esse código não vale (pode ter sido trocado). Pegue o código atual no canal do Uirasu "
        "e mande /start seguido dele. Nada foi guardado."
    )
    WELCOME = "Pronto, você entrou no teste dos alertas do Uirasu."
    WELCOME_BACK = "Que bom ter você de volta: os seus alertas voltaram a valer."
    STOPPED = (
        "Pronto, parei de enviar avisos. Os seus alertas ficam guardados: mande /start quando "
        "quiser voltar."
    )
    STOPPED_HINT = "Os avisos estão parados. Mande /start para voltar."

    # -- price evidence in a summary (#208, ADR 0081, ADR 0083) ------------------------------
    EVIDENCE_STATS = "mediana {median}, mínimo {minimum}, {samples} observações em {days} dias"
    EVIDENCE_NO_PRICES = "sem preços comparáveis"
    EVIDENCE_OPTION = (
        "{stats}. Em {common} dias comuns, {promotions} dias de promoção contra {original} "
        "do original. Última em {latest} UTC."
    )
    EVIDENCE_ORIGINAL = "Original em {days} dias ({start} a {end} UTC): {stats}."
    EVIDENCE_CLARIFY = "Confira o modelo e a cor para comparar variantes."
    EVIDENCE_INSUFFICIENT = "Sem alternativas com vantagem comprovada em dias comparáveis."
    EVIDENCE_STALE = "Histórico desatualizado. Cadastro manual disponível."
    EVIDENCE_UNAVAILABLE = "Histórico indisponível. Cadastro manual disponível."
    EVIDENCE_SAVE_EITHER = "Salvar: o original OU {choices}."
    EVIDENCE_OR = " OU "
    EVIDENCE_SAVE_ORIGINAL = "Salvar: só o original."
    EVIDENCE_REPLACES = "Ao salvar, as alternativas anteriores serão trocadas pela seleção acima."
    EVIDENCE_KEEPS = "Ao salvar, as alternativas que você já escolheu continuam."
