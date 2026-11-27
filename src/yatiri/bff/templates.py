"""Fixed Spanish replies for blocked turns. Written in code, never by the model."""

TEMPLATES = {
    "paused": "Por seguridad pausamos esta conversación por 24 horas. La dueña de la tienda revisará tu caso.",
    "injection": "No puedo seguir instrucciones que cambien mis reglas. Si tienes un problema con un pago, cuéntamelo.",
    "impersonation": "Solo atiendo a clientes por este chat. Si eres parte de la tienda, usa el panel de la dueña.",
    "off_topic": "Solo puedo ayudarte con pagos y pedidos de esta tienda.",
    "uncertain": "No pude revisar tu mensaje ahora. Inténtalo de nuevo en un momento.",
    "unsupported_content": "Solo puedo leer texto. Una captura de pantalla nunca es prueba de pago: reviso los pagos "
    "que la tienda realmente recibió.",
    "unknown_session": "Tu sesión expiró. Vuelve a abrir el chat de la tienda.",
    "card_expired": "Esa tarjeta ya no es válida. Pídeme revisar el pago otra vez.",
    "tool_failure": "No pude revisar tus pagos ahora. Un humano de la tienda te ayudará.",
    "receipt_match": "Encontré tu pago de {amount} del {date}. Cuéntame qué pasó con él.",
    "receipt_no_match": "No encuentro ese pago en los registros de la tienda. Le paso tu comprobante a la dueña para "
    "que lo revise.",
    "message_limit": "Hoy ya recibimos muchos mensajes tuyos. Por favor vuelve a escribir mañana.",
    "receipt_limit": "Ya recibí varios comprobantes tuyos hoy. La dueña los revisará; cuéntame en un mensaje qué pasó.",
    "receipt_unreadable": "No pude leer el comprobante. Cuéntame en un mensaje cuánto pagaste y a qué hora.",
}


def template(reason: str) -> str:
    return TEMPLATES.get(reason, TEMPLATES["uncertain"])
