# Cuentas por Pagar

Este modulo debe manejarse como un desarrollo independiente del modulo `CFDI_PDF`.

## Estado actual

La carpeta ya queda separada como un proyecto propio. Conserva los archivos originales de referencia y ahora agrega una aplicacion independiente:

- `Cuentas por pagar.html`: interfaz de conciliacion de CXP.
- `Concilia.docx`: documento funcional/tecnico.
- `OCC-TIJ13856.pdf`: PDF de prueba de orden de compra.
- `Recepcion-REC-ALM2836.pdf`: PDF de prueba de recepcion.
- `xml.xml`: XML CFDI de prueba.
- `backend/`: API Flask propia de Cuentas por Pagar.
- `frontend/`: pantalla local propia servida por el backend.
- `data/`: base SQLite local del modulo.
- `Dockerfile`, `docker-compose.yml`, `render.yaml`: despliegue local/VPS.

La pantalla HTML original se conserva como referencia historica. La aplicacion nueva se abre desde el backend propio.

## Separacion requerida

Para que este modulo sea independiente, debe tener su propio stack:

- Frontend propio de Cuentas por Pagar.
- Backend/API propio de Cuentas por Pagar.
- Base de datos propia de conciliacion.
- Modelos propios para ordenes de compra, recepciones, proveedores, conciliaciones y auditoria.
- Configuracion propia de despliegue.

Puede consultar XMLs generados o almacenados por `CFDI_PDF`, pero no debe depender de esa aplicacion para funcionar.

## Stack

- Backend: Python + Flask.
- Servidor produccion: Gunicorn.
- Base local: SQLite.
- Contenedor: Docker.
- Frontend operativo: HTML/CSS/JS servido por Flask.
- Persistencia VPS: disco persistente montado en `/app/data`.

## Uso local

Desde esta carpeta:

```bash
./run-local.sh
```

URL local:

```text
http://localhost:5070
```

Este modo es para desarrollo y recarga automatica al guardar cambios.

## Control rapido (sin consola compleja)

Desde esta carpeta:

```bash
./scripts/start-cxp.sh
./scripts/status-cxp.sh
./scripts/stop-cxp.sh
```

## Arranque automatico en Mac (launchd)

Instalar una sola vez:

```bash
./scripts/install-launchd.sh
```

Con esto CXP arranca automaticamente al iniciar sesion en tu Mac y se reinicia si se cae.

Desinstalar:

```bash
./scripts/uninstall-launchd.sh
```

## Uso local con Docker

```bash
docker compose up --build
```

URL local:

```text
http://localhost:5070
```

## Despliegue VPS/Render

El archivo `render.yaml` deja preparado el servicio Docker con disco persistente.
En produccion definir:

```text
DB_PATH=/app/data/cxp_data.db
APP_API_KEY=<clave-segura>
ALLOWED_ORIGINS=https://tu-dominio.com
```

## Funciones incluidas

- Carga directa de XML CFDI.
- Carga por lote de XML CFDI.
- Importacion de PDF de orden de compra o recepcion.
- Base propia para facturas, OC, recepciones, partidas, conciliaciones y auditoria.
- Conciliacion OC vs recepcion vs factura.
- Tolerancias configurables.
- Proteccion opcional por API key para produccion.
- Rutas destructivas de sandbox deshabilitadas por defecto.

## Relacion permitida con CFDI_PDF

La independencia recomendada es:

- `CFDI_PDF`: recibe XMLs, los parsea, genera representacion impresa PDF y administra el repositorio fiscal.
- `Cuentas por Pagar`: toma XMLs propios o importados desde `CFDI_PDF`, cruza contra OC/recepciones y decide estatus de conciliacion.

La comunicacion, si se necesita, debe ser por una API clara o por intercambio de archivos/exportaciones, no compartiendo codigo interno ni base de datos principal.

## No debe mezclarse

Este modulo no debe guardar su logica dentro de `CFDI_PDF/server.py`.
Tampoco debe depender de rutas locales como `/Users/.../CFDI_PDF/server.py` ni de `localhost:5050` para produccion.

## Siguiente paso recomendado

La estructura objetivo queda asi:

```text
Cuentas por pagar/
  backend/
  frontend/
  data/
  docs/
  README.md
```
