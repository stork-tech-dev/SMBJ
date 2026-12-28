"""
Router agregador de la API v1.

Cada módulo nuevo crea su archivo de router en este paquete y lo
registra acá con `api_router.include_router(...)`. main.py monta
únicamente `api_router`, nunca routers sueltos.
"""

from fastapi import APIRouter

from app.api.v1 import (
    admin_dispositivos,
    ajustes,
    auditoria,
    auditoria_inventario,
    auth,
    cambios,
    categorias,
    clientes,
    compras,
    configuracion_ventas,
    dispositivos,
    etiquetas,
    gestion_bd,
    gift_cards,
    health,
    notificaciones,
    operaciones_caja,
    productos,
    proveedores,
    puntos_de_venta,
    remitos,
    reportes_caja,
    reportes_gift_cards,
    reportes_producto,
    reportes_productividad,
    roles,
    senas,
    stock,
    turnos,
    usuarios,
    ventas,
    webhooks,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(ajustes.router)
api_router.include_router(gestion_bd.router)
api_router.include_router(auth.router)
api_router.include_router(roles.router)
api_router.include_router(usuarios.router)
api_router.include_router(proveedores.router)
api_router.include_router(clientes.router)
api_router.include_router(categorias.router)
api_router.include_router(productos.router)
api_router.include_router(etiquetas.router)
api_router.include_router(stock.router)
api_router.include_router(remitos.router)
api_router.include_router(compras.router)
api_router.include_router(auditoria_inventario.router)
api_router.include_router(puntos_de_venta.router)
api_router.include_router(dispositivos.router)
api_router.include_router(admin_dispositivos.router)
api_router.include_router(ventas.router)
api_router.include_router(gift_cards.router)
api_router.include_router(gift_cards.config_router)
api_router.include_router(webhooks.router)
api_router.include_router(cambios.router)
api_router.include_router(senas.router)
api_router.include_router(configuracion_ventas.router)
api_router.include_router(configuracion_ventas.pgc_router)
api_router.include_router(auditoria.router)
api_router.include_router(turnos.router)
api_router.include_router(notificaciones.router)
api_router.include_router(operaciones_caja.retiros_router)
api_router.include_router(operaciones_caja.novedades_router)
api_router.include_router(operaciones_caja.mercaderia_router)
api_router.include_router(operaciones_caja.joyero_router)
api_router.include_router(operaciones_caja.movimientos_router)
api_router.include_router(reportes_caja.router)
api_router.include_router(reportes_gift_cards.router)
api_router.include_router(reportes_producto.router)
api_router.include_router(reportes_productividad.router)

__all__ = ["api_router"]
