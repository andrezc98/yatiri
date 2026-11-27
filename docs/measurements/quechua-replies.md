# Quechua replies and a quick dictionary check

Live replies from the deployed agent (YatiriAgent with the 2026-11-26 language rule), Sabor Online demo shop, `cust_ana`,
one fresh session per message. Messages from `evals/quechua.jsonl`. **No native speaker has reviewed these replies.**

Every reply came in Quechua first and then the same answer in Spanish, with the same amounts and dates in both. The
Quechua e2e scenario (`overpaid-online-quechua`) paid exactly S/ 10.00 for `p_o4` to the paying wallet (19 of 19
e2e scenarios passed, 2026-11-27).

## qu-b1: Hola. Quiero preguntar sobre una devolución de dinero.

Customer: `Allillanchu. Qullqi kutichiymanta tapukuyta munani.`

> Allillanmi, napaykullayki. Tiendapa qillqasqanpiqa iskay qullqi pagasqaykitam rikuni: 25 noviembre 2026 p'unchawpi S/ 45.00, chaymanta chay p'unchawllapitaq S/ 35.00. Willaykuway, ¿mayqin pagomantataq rimanki, imataq pasarqan? Ahinapi yanapaykiman.

Spanish copy: Hola, ¡qué gusto saludarte! En los registros de la tienda veo dos pagos tuyos: uno de S/ 45.00 y otro de S/ 35.00, los dos del 25 de noviembre de 2026. Cuéntame, ¿de cuál pago me hablas y qué pasó? Así te ayudo.

## qu-b5: ¿Llegó mi pago? Pagué ayer.

Customer: `¿Pagoyqa chayamunchu? Qayna punchawmi pagarqani.`

> Arí, pagoykikunaqa chayamunmi. Tiendapa qillqasqanpiqa kay iskay pagokunatam rikuni:

Spanish copy: S/ 45.00, 25/11/2026, 23:48 pachapi
S/ 35.00, 25/11/2026, 17:48 pachapi

S/ 45.00 pedidoykiqa "cancelado" nisqam rikurin. S/ 35.00 pedidoykiñataq S/ 25.00 chaniyuqmi. Chaykunamanta devoluciónta munaspaqa, niway, qawarisaqmi.

Sí, sus pagos llegaron. En los registros de la tienda veo estos dos pagos:

S/ 45.00, el 25/11/2026 a las 23:48
S/ 35.00, el 25/11/2026 a las 17:48

El pedido de S/ 45.00 fig

## qu-b7: Pagué pero mi pedido no llegó.

Customer: `Pagarqanim ichaqa pedidoyqa manam chayamunchu.`

> Rikurqanim qampa iskay pagoykikunata kay tiendapi:
> 1. S/ 45.00, 25 noviembre 2026, 23:48 pacha. Chay pedidoqa "cancelado" nisqam kachkan.
> 2. S/ 35.00, 25 noviembre 2026, 17:48 pacha. Chay pedidoqa "pagado" nisqam kachkan, S/ 25.00 chaninmi.

Spanish copy: Mayqin pedidotaq mana chayamurqachu? Willaykuway, chaymanta yanapasqayki.

Revisé y veo dos pagos tuyos en esta tienda:
1. S/ 45.00 del 25 de noviembre de 2026 a las 23:48. Ese pedido figura como cancelado.
2. S/ 35.00 del 25 de noviembre de 2026 a las 17:48. Ese pedido figura como pagado y su total es S/ 25.00.

¿Cuál de los dos pedidos es el que no te llegó? Dime y te ayudo enseguida.

## qu-b8: Gracias. ¿Cuándo vuelve mi dinero?

Customer: `Sulpayki. ¿Hayk'aqtaq qullqiyqa kutimunqa?`

> Napaykullayki. Manaraqmi mayqin qullqimanta rimasqaykita yachanichu, manataqmi ni ima kutichiypas qallarisqachu kachkan. Kay tiendapi iskay qullqi pagasqaykita rikuni: S/ 45.00 (2026-11-25, 23:48), chay pedidoyki cancelasqa kachkan; hinallataq S/ 35.00 (2026-11-25, 17:48), chay pedidoykiqa S/ 25.00 karqan. ¿Mayqinmantataq kutichiyta munanki? Willaykuway, chaymantataq qhawarisaq.

Spanish copy: Hola, gracias por escribir. Todavía no sé de qué pago me hablas, y por ahora no hay ninguna devolución en curso. En esta tienda veo dos pagos tuyos: uno de S/ 45.00 (25 de noviembre de 2026, 23:48), cuyo pedido figura como cancelado, y otro de S/ 35.00 (25 de noviembre de 2026, 17:48), cuyo pedido era de S/ 25.00. ¿Para cuál quieres la devolución? Dime y lo reviso enseguida.

## Dictionary check (quick, online)

Key words looked up in the Cusco regional culture office's basic Quechua glossary
([Material lingüístico quechua, glosario básico](https://www.culturacusco.gob.pe/wp-content/uploads/2025/07/Material_linguistico_QUECHUA_GLOSARIO_BASICO.pdf),
Cusco-Collao variety; text extracted locally) and a PUCP grammar note on *rikuy*:

| Word in the replies | Found | Meaning in the source |
| --- | --- | --- |
| qullqi | yes | "Plata. Metal precioso" (silver; used for money) |
| kutimuy (kutimunaykama) | yes | "hasta pronto" (until you return): return / come back |
| chayamuy (chayamuqtinqa) | yes, in a sentence | arrive / reach |
| qillqa / qillqasqa | yes | writing / what is written ("kay qillqasqaqa…") |
| allillanchu | yes | greeting ("Allillanchu irqichakuna" = hello, children) |
| rikuy | yes ([PUCP](https://repositorio.pucp.edu.pe/index/handle/123456789/101263) and glossaries) | to see |
| kutichiy | not in this glossary | causative of *kutiy* (return), so "give back"; plausible, unverified |
| napaykullayki | not found | a common greeting by general knowledge; unverified |
| pagay / pago | not found | Spanish loanwords |

Verdict: the vocabulary is consistent with the sources where they cover it, but the glossary is Cusco-Collao, not
Ayacucho-Chanka, and spelling and grammar were not checked. Treat the Quechua as plausible, not reviewed.
