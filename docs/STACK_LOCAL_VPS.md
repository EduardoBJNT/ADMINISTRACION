# Stack Local y VPS

## Aplicacion

Cuentas por Pagar es independiente de `CFDI_PDF`.

## Responsabilidad

- Importar ordenes de compra PDF.
- Importar recepciones PDF.
- Recibir XML CFDI.
- Conciliar factura vs OC vs recepcion.
- Mantener auditoria y tolerancias.

## Stack

- Python + Flask.
- Gunicorn para produccion.
- SQLite para local/VPS pequeno.
- Docker para despliegue.
- Frontend estatico servido por Flask.

## Puertos locales

- Cuentas por Pagar: `http://localhost:5070`
- CFDI_PDF: `http://localhost:5050`

## Produccion

Para VPS o Render:

- montar disco persistente en `/app/data`;
- configurar `DB_PATH=/app/data/cxp_data.db`;
- configurar `APP_API_KEY`;
- configurar `ALLOWED_ORIGINS` con el dominio real.

## Integracion opcional con CFDI_PDF

Se recomienda una de estas opciones:

- exportar XML/JSON desde CFDI_PDF e importar en Cuentas por Pagar;
- crear endpoint de consulta por UUID/RFC/fecha;
- usar una carpeta comun de intercambio.

No se recomienda compartir directamente la base SQLite.
