"""
Excel de los Reportes de Gift Cards: baja a filas el dict de cada función de
`services/reportes_gift_cards.py`, con todas las filas y los subtotales en
negrita (como Reportes de Caja).
"""

from app.reports.reportes_caja_excel import _Tabla
from app.services.reportes_gift_cards import ORIGENES


def _fecha(valor, con_hora=False) -> str:
    if valor is None:
        return ""
    return valor.strftime("%d/%m/%Y %H:%M" if con_hora else "%d/%m/%Y")


def xls_movimientos(datos: dict) -> bytes:
    t = _Tabla()
    for f in datos["filas"]:
        t.fila([_fecha(f["fecha_emision"]), ORIGENES[f["origen"]], f["punto_de_venta"] or "",
                f["usuario"], f["motivo_emision"] or "", f["valor"], f["cobrado"],
                f["estado"].capitalize(), _fecha(f["fecha_vencimiento"]),
                _fecha(f["fecha_uso"], True), f["punto_de_venta_uso"] or "",
                _fecha(f["fecha_anulacion"], True)],
               rojo=f["estado"] == "anulada")
    for s in datos["por_estado"]:
        t.fila([f"Subtotal {s['estado']}", f"{s['cantidad']} gift cards", "", "", "",
                s["valor"], s["cobrado"], "", "", "", "", ""], negrita=True)
    for s in datos["por_origen"]:
        t.fila([f"Subtotal {ORIGENES[s['origen']].lower()}", f"{s['cantidad']} gift cards", "", "",
                "", s["valor"], s["cobrado"], "", "", "", "", ""], negrita=True)
    t.fila(["Total", "", "", "", "", datos["total_valor"], datos["total_cobrado"],
            "", "", "", "", ""], negrita=True)
    return t.xls("Gift cards emitidas",
                 ["Emisión", "Origen", "Local", "Vendedora / Emitió", "Motivo", "Valor", "Cobrado",
                  "Estado", "Vence", "Usada el", "Local de uso", "Anulada el"],
                 montos=[5, 6], anchos=[12, 20, 20, 22, 26, 14, 14, 12, 12, 17, 20, 17])


def xls_pendientes(datos: dict) -> bytes:
    t = _Tabla()
    for f in datos["filas"]:
        anio, mes = f["mes"].split("-")
        t.fila([f"{mes}/{anio}", f["vendidas"], f["valor_vendidas"], f["regalo"], f["valor_regalo"],
                f["valor_vendidas"] + f["valor_regalo"]])
    t.fila(["Total", "", "", "", "", datos["total"]], negrita=True)
    return t.xls("Gift cards sin usar",
                 ["Vence (mes)", "Vendidas", "Valor vendidas", "De regalo", "Valor de regalo", "Total"],
                 montos=[2, 4, 5], anchos=[14, 10, 16, 10, 16, 16])


def xls_claves_fallidas(datos: dict) -> bytes:
    t = _Tabla()
    for f in datos["filas"]:
        t.fila([_fecha(f["timestamp"], True), f["punto_de_venta"], f["usuario"],
                f"····{f['codigo_ultimos']}"])
    for u in datos["por_usuario"]:
        t.fila([f"Total {u['usuario']}", "", "", u["cantidad"]], negrita=True)
    return t.xls("Claves mal puestas", ["Fecha y hora", "Local", "Usuario", "Gift card"],
                 montos=[], anchos=[18, 24, 24, 14])


def xls_mails_repetidos(datos: dict) -> bytes:
    t = _Tabla()
    for f in datos["filas"]:
        t.fila([f["mail"], f["cantidad"], f["valor"], ", ".join(f["locales"])])
    return t.xls("Mails repetidos", ["Mail", "Gift cards", "Valor total", "Locales"],
                 montos=[2], anchos=[34, 12, 16, 40])
