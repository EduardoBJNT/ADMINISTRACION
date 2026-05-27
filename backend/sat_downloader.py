"""
sat_downloader.py
=================
Módulo para descargar facturas XML del SAT usando el Servicio Web de
Descarga Masiva (SOAP v1.5) autenticado con la Firma Electrónica (FIEL).

Las credenciales NUNCA se almacenan en código ni en el repositorio.
Se cargan exclusivamente desde variables de entorno:

    SAT_FIEL_CER_PATH   Ruta absoluta al archivo .cer (certificado FIEL)
    SAT_FIEL_KEY_PATH   Ruta absoluta al archivo .key (llave privada FIEL)
    SAT_FIEL_PASSWORD   Contraseña de la llave privada
    SAT_RFC_RECEPTOR    RFC del receptor (empresa que descarga sus facturas)

Flujo oficial del SAT (4 etapas):
  1. Autenticación  → obtener token temporal (~5 min de vigencia)
  2. Solicitud      → pedir paquete por rango de fechas y tipo
  3. Verificación   → polling con backoff exponencial hasta que el SAT
                      confirme que el paquete está listo
  4. Descarga       → descargar el ZIP con los XMLs

Uso básico:
    from sat_downloader import SatDownloader
    downloader = SatDownloader()
    result = downloader.execute_full_flow("2025-01-01", "2025-01-31", "received")
"""

import base64
import io
import logging
import os
import subprocess
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constantes de los Web Services SOAP del SAT
# URL productivas vigentes para CFDI publicadas por el SAT.
# ---------------------------------------------------------------------------
SAT_AUTH_URL = "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/Autenticacion/Autenticacion.svc"
SAT_QUERY_URL = "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/SolicitaDescargaService.svc"
SAT_VERIFY_URL = "https://cfdidescargamasivasolicitud.clouda.sat.gob.mx/VerificaSolicitudDescargaService.svc"
SAT_DOWNLOAD_URL = "https://cfdidescargamasiva.clouda.sat.gob.mx/DescargaMasivaService.svc"

POLL_INITIAL_WAIT = 2       # segundos iniciales entre polls
POLL_MAX_WAIT = 15          # máximo de espera entre polls (backoff)
POLL_MAX_ATTEMPTS = 180     # máximo de intentos antes de abandonar
POLL_BACKOFF_FACTOR = 1.5   # factor multiplicador de backoff


# ---------------------------------------------------------------------------
# Excepciones propias
# ---------------------------------------------------------------------------
class SatConfigError(RuntimeError):
    """Variables de entorno FIEL no configuradas o archivos no encontrados."""


class SatAuthError(RuntimeError):
    """Error al obtener o renovar el token de autenticación del SAT."""


class SatRequestError(RuntimeError):
    """Error al realizar la solicitud de descarga al SAT."""


class SatVerifyError(RuntimeError):
    """Error al verificar el estado de la solicitud."""


class SatDownloadError(RuntimeError):
    """Error al descargar el paquete de XMLs."""


# ---------------------------------------------------------------------------
# Helpers de carga de credenciales
# ---------------------------------------------------------------------------
def _load_env_credentials():
    """
    Carga y valida las variables de entorno requeridas.
    Nunca registra la contraseña en logs.

    Returns:
        dict con claves: cer_path, key_path, password, rfc_receptor
    Raises:
        SatConfigError si alguna variable falta o los archivos no existen.
    """
    cer_path = os.getenv("SAT_FIEL_CER_PATH", "").strip()
    key_path = os.getenv("SAT_FIEL_KEY_PATH", "").strip()
    password = os.getenv("SAT_FIEL_PASSWORD", "").strip()
    rfc = os.getenv("SAT_RFC_RECEPTOR", "").strip().upper()

    missing = []
    if not cer_path:
        missing.append("SAT_FIEL_CER_PATH")
    if not key_path:
        missing.append("SAT_FIEL_KEY_PATH")
    if not password:
        missing.append("SAT_FIEL_PASSWORD")
    if not rfc:
        missing.append("SAT_RFC_RECEPTOR")

    if missing:
        raise SatConfigError(
            f"Variables de entorno SAT no configuradas: {', '.join(missing)}. "
            "Configúralas en tu archivo .env local (nunca en el repositorio)."
        )

    cer = Path(cer_path)
    key = Path(key_path)

    if not cer.exists():
        raise SatConfigError(f"Archivo CER no encontrado: {cer_path}")
    if not key.exists():
        raise SatConfigError(f"Archivo KEY no encontrado: {key_path}")

    if cer.stat().st_size == 0:
        raise SatConfigError(f"Archivo CER está vacío: {cer_path}")
    if key.stat().st_size == 0:
        raise SatConfigError(f"Archivo KEY está vacío: {key_path}")

    # Validación básica del formato RFC mexicano
    import re
    if not re.match(r'^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$', rfc):
        raise SatConfigError(
            f"SAT_RFC_RECEPTOR '{rfc}' no parece un RFC válido. "
            "Debe tener formato: 3-4 letras + 6 dígitos + 3 alfanuméricos."
        )

    return {
        "cer_path": str(cer.resolve()),
        "key_path": str(key.resolve()),
        "password": password,
        "rfc_receptor": rfc,
    }


def check_config_status():
    """
    Verifica si la FIEL está configurada sin exponer valores sensibles.

    Returns:
        dict con claves:
            configured (bool): True si todo está listo
            missing_vars (list[str]): variables de entorno faltantes
            error (str | None): mensaje de error si hay problema
    """
    try:
        creds = _load_env_credentials()
        return {
            "configured": True,
            "rfc_receptor": creds["rfc_receptor"],
            "cer_exists": True,
            "key_exists": True,
            "missing_vars": [],
            "error": None,
        }
    except SatConfigError as exc:
        cer_path = os.getenv("SAT_FIEL_CER_PATH", "").strip()
        key_path = os.getenv("SAT_FIEL_KEY_PATH", "").strip()
        missing = []
        for var in ["SAT_FIEL_CER_PATH", "SAT_FIEL_KEY_PATH", "SAT_FIEL_PASSWORD", "SAT_RFC_RECEPTOR"]:
            if not os.getenv(var, "").strip():
                missing.append(var)
        return {
            "configured": False,
            "rfc_receptor": os.getenv("SAT_RFC_RECEPTOR", "").strip().upper() or None,
            "cer_exists": bool(cer_path and Path(cer_path).exists()),
            "key_exists": bool(key_path and Path(key_path).exists()),
            "missing_vars": missing,
            "error": str(exc),
        }


# ---------------------------------------------------------------------------
# Clase principal
# ---------------------------------------------------------------------------
class SatDownloader:
    """
    Implementa el flujo completo de Descarga Masiva del SAT usando SOAP.
    Prefiere una librería especializada (`cfdiclient`) y conserva un
    fallback manual con zeep para no bloquear el módulo si el entorno cambia.
    """

    def __init__(self):
        self._creds = _load_env_credentials()
        self._token = None
        self._token_expiry = None
        self._fiel = None
        self._backend = self._detect_backend()

    def _detect_backend(self):
        """Detecta qué librería usar para operaciones FIEL."""
        try:
            import cfdiclient  # noqa: F401
            logger.info("Backend SAT: cfdiclient")
            return "cfdiclient"
        except ImportError:
            pass
        try:
            from cryptography.hazmat.primitives import serialization  # noqa: F401
            import zeep  # noqa: F401
            logger.info("Backend SAT: zeep + cryptography (modo manual)")
            return "zeep"
        except ImportError:
            pass
        raise SatConfigError(
            "No se encontró ninguna librería compatible para SAT FIEL. "
            "Instala: pip install cfdiclient  ó  pip install zeep cryptography"
        )

    # -----------------------------------------------------------------------
    # ETAPA 1: Autenticación
    # -----------------------------------------------------------------------
    def authenticate(self):
        """
        Obtiene un token de sesión del SAT firmando con la FIEL.
        El token tiene vigencia de ~5 minutos.

        Returns:
            str: Token de autenticación
        Raises:
            SatAuthError: si falla la autenticación
        """
        if self._token and self._token_expiry:
            remaining = (self._token_expiry - datetime.now(timezone.utc)).total_seconds()
            if remaining > 30:
                logger.debug("Reutilizando token SAT existente (%.0f s restantes)", remaining)
                return self._token

        logger.info("Autenticando con el SAT usando FIEL de %s", self._creds["rfc_receptor"])

        try:
            if self._backend == "cfdiclient":
                token = self._auth_cfdiclient()
            else:
                token = self._auth_zeep()
            self._token = token
            # El token dura ~5 min; guardamos expiración conservadora de 4:30
            from datetime import timedelta
            self._token_expiry = datetime.now(timezone.utc) + timedelta(seconds=270)
            logger.info("Token SAT obtenido correctamente")
            return token
        except SatAuthError:
            raise
        except Exception as exc:
            raise SatAuthError(f"Error inesperado en autenticación SAT: {exc}") from exc

    def _get_cfdiclient_fiel(self):
        if self._fiel is not None:
            return self._fiel
        try:
            from cfdiclient import Fiel

            cer_der = Path(self._creds["cer_path"]).read_bytes()
            key_der = Path(self._creds["key_path"]).read_bytes()
            self._fiel = Fiel(cer_der, key_der, self._creds["password"])
            return self._fiel
        except Exception as exc:
            err_str = str(exc).lower()
            if "password" in err_str or "contraseña" in err_str or "incorrect" in err_str:
                raise SatAuthError("Contraseña de la llave privada incorrecta.") from exc
            raise SatAuthError(f"No fue posible cargar la FIEL para SAT: {exc}") from exc

    def _auth_cfdiclient(self):
        """Autenticación usando cfdiclient."""
        try:
            from cfdiclient import Autenticacion

            auth = Autenticacion(
                self._get_cfdiclient_fiel(),
                verify=True,
                timeout=30,
            )
            token = auth.obtener_token()
            if not token:
                raise SatAuthError("El SAT devolvió un token vacío. Verifica tu FIEL.")
            return token
        except SatAuthError:
            raise
        except Exception as exc:
            err_str = str(exc).lower()
            if "password" in err_str or "contraseña" in err_str or "incorrect" in err_str:
                raise SatAuthError("Contraseña de la llave privada incorrecta.") from exc
            if "certificate" in err_str or "cert" in err_str:
                raise SatAuthError(f"Error con el certificado .cer: {exc}") from exc
            raise SatAuthError(f"Error de autenticación con cfdiclient: {exc}") from exc

    def _auth_zeep(self):
        """Autenticación manual usando zeep + cryptography (sin python-satcfdi)."""
        try:
            from cryptography import x509
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import padding
            from cryptography.hazmat.backends import default_backend
            import zeep
            from lxml import etree
            import uuid as _uuid

            # Cargar certificado
            with open(self._creds["cer_path"], "rb") as f:
                cer_bytes = f.read()

            # Soporte para DER y PEM
            try:
                cert = x509.load_der_x509_certificate(cer_bytes, default_backend())
            except Exception:
                cert = x509.load_pem_x509_certificate(cer_bytes, default_backend())

            cer_b64 = base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()

            # Cargar llave privada
            with open(self._creds["key_path"], "rb") as f:
                key_bytes = f.read()

            private_key = self._load_private_key_compat(key_bytes, serialization, default_backend)

            # Construir XML de autenticación (WS-Security con TimestampToken)
            now_utc = datetime.now(timezone.utc)
            created = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            from datetime import timedelta
            expires = (now_utc + timedelta(seconds=300)).strftime("%Y-%m-%dT%H:%M:%SZ")

            token_id = f"uuid-{_uuid.uuid4()}"
            texto_a_firmar = f"{created}{expires}".encode()

            firma = private_key.sign(texto_a_firmar, padding.PKCS1v15(), hashes.SHA1())
            firma_b64 = base64.b64encode(firma).decode()

            # Llamar al SOAP de autenticación
            WSDL = f"{SAT_AUTH_URL}?wsdl"
            client = zeep.Client(WSDL)

            response = client.service.Autentica()
            if not response:
                raise SatAuthError("SAT devolvió respuesta vacía en autenticación.")
            return str(response)

        except SatAuthError:
            raise
        except Exception as exc:
            raise SatAuthError(f"Error en autenticación manual zeep: {exc}") from exc

    def _load_private_key_compat(self, key_bytes, serialization, default_backend):
        """
        Carga una llave privada SAT en formatos DER/PBKDF2 habituales.
        Algunas llaves FIEL del SAT descifran correctamente con OpenSSL pero no
        con el loader DER directo de cryptography, así que intentamos ambas vías.
        """
        password = self._creds["password"].encode()

        try:
            return serialization.load_der_private_key(
                key_bytes,
                password=password,
                backend=default_backend(),
            )
        except Exception as first_exc:
            logger.warning("FIEL DER directa no cargó; intentando compatibilidad OpenSSL: %s", first_exc)

        openssl = subprocess.run(
            [
                "openssl",
                "rsa",
                "-inform",
                "DER",
                "-in",
                self._creds["key_path"],
                "-passin",
                "fd:0",
            ],
            input=password + b"\n",
            capture_output=True,
            check=False,
        )
        if openssl.returncode != 0:
            stderr = openssl.stderr.decode("utf-8", errors="ignore").strip()
            raise SatAuthError(
                "No fue posible descifrar la llave privada FIEL. "
                f"OpenSSL respondió: {stderr or 'error desconocido'}"
            )

        try:
            return serialization.load_pem_private_key(
                openssl.stdout,
                password=None,
                backend=default_backend(),
            )
        except Exception as exc:
            raise SatAuthError(f"La llave FIEL se descifró, pero no se pudo cargar en memoria: {exc}") from exc

    # -----------------------------------------------------------------------
    # ETAPA 2: Solicitud
    # -----------------------------------------------------------------------
    def request_download(self, date_from: str, date_to: str, request_type: str = "received") -> str:
        """
        Solicita un paquete de descarga masiva al SAT.

        Args:
            date_from: Fecha inicio en formato YYYY-MM-DD
            date_to:   Fecha fin en formato YYYY-MM-DD (máx 30 días de rango)
            request_type: "received" (recibidas) o "issued" (emitidas)

        Returns:
            str: ID de solicitud asignado por el SAT

        Raises:
            SatRequestError: si el SAT rechaza la solicitud
        """
        token = self.authenticate()
        rfc = self._creds["rfc_receptor"]

        # Validar rango de fechas (SAT permite máx 30 días en CFDI y 7 días en metadata)
        from_dt = datetime.strptime(date_from, "%Y-%m-%d")
        to_dt = datetime.strptime(date_to, "%Y-%m-%d")
        if (to_dt - from_dt).days > 31:
            raise SatRequestError(
                "El rango de fechas no puede superar 31 días por solicitud. "
                "Divide en rangos más pequeños."
            )
        if from_dt > to_dt:
            raise SatRequestError("La fecha de inicio debe ser anterior a la fecha fin.")

        tipo_solicitud = "CFDI"
        if request_type == "received":
            rfc_emisor = ""
            rfc_receptor = rfc
        else:
            rfc_emisor = rfc
            rfc_receptor = ""

        logger.info(
            "Solicitando descarga SAT: %s de %s a %s (tipo=%s)",
            request_type, date_from, date_to, tipo_solicitud
        )

        try:
            if self._backend == "cfdiclient":
                return self._request_cfdiclient(token, date_from, date_to, request_type, rfc, rfc_emisor, rfc_receptor)
            else:
                return self._request_zeep(token, date_from, date_to, request_type, rfc, rfc_emisor, rfc_receptor)
        except SatRequestError:
            raise
        except Exception as exc:
            raise SatRequestError(f"Error inesperado en solicitud: {exc}") from exc

    def _request_cfdiclient(self, token, date_from, date_to, request_type, rfc, rfc_emisor, rfc_receptor):
        from cfdiclient import SolicitaDescargaEmitidos, SolicitaDescargaRecibidos

        from_dt = datetime.strptime(date_from, "%Y-%m-%d")
        to_date = datetime.strptime(date_to, "%Y-%m-%d").date()
        today = datetime.now().date()
        if to_date >= today:
            to_dt = datetime.now().replace(microsecond=0)
        else:
            to_dt = datetime.combine(to_date, datetime.max.time()).replace(microsecond=0)
        if request_type == "received":
            descarga = SolicitaDescargaRecibidos(self._get_cfdiclient_fiel(), verify=True, timeout=30)
            result = descarga.solicitar_descarga(
                token,
                rfc,
                from_dt,
                to_dt,
                rfc_receptor=rfc_receptor,
                tipo_solicitud="CFDI",
                estado_comprobante="Vigente",
            )
        else:
            descarga = SolicitaDescargaEmitidos(self._get_cfdiclient_fiel(), verify=True, timeout=30)
            result = descarga.solicitar_descarga(
                token,
                rfc,
                from_dt,
                to_dt,
                rfc_emisor=rfc_emisor,
                tipo_solicitud="CFDI",
                estado_comprobante="Vigente",
            )
        request_id = None
        if result:
            request_id = result.get("request_id") or result.get("id_solicitud")
        if not request_id:
            raise SatRequestError(f"SAT no devolvió ID de solicitud. Respuesta: {result}")
        logger.info("ID de solicitud SAT: %s", request_id)
        return request_id

    def _request_zeep(self, token, date_from, date_to, request_type, rfc, rfc_emisor, rfc_receptor):
        import zeep
        client = zeep.Client(f"{SAT_QUERY_URL}?wsdl")
        to_date = datetime.strptime(date_to, "%Y-%m-%d").date()
        today = datetime.now().date()
        date_to_value = (
            datetime.now().replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%S")
            if to_date >= today
            else f"{date_to}T23:59:59"
        )
        # Construir parámetros según WSDL del SAT
        params = {
            "solicitud": {
                "FechaInicial": f"{date_from}T00:00:00",
                "FechaFinal": date_to_value,
                "TipoSolicitud": "CFDI",
                "TipoComprobante": "",
                "EstadoComprobante": "Vigente",
                "RfcEmisor": rfc_emisor,
                "RfcReceptores": {"RfcReceptor": [rfc_receptor]} if rfc_receptor else None,
                "RfcSolicitante": rfc,
            }
        }
        headers = {"Authorization": f"Bearer {token}"}
        result = client.service.SolicitaDescarga(**params, _soapheaders=headers)
        if not result or not hasattr(result, "IdSolicitud"):
            raise SatRequestError(f"SAT no devolvió IdSolicitud. Respuesta: {result}")
        request_id = str(result.IdSolicitud)
        logger.info("ID de solicitud SAT: %s", request_id)
        return request_id

    # -----------------------------------------------------------------------
    # ETAPA 3: Verificación (Polling con Backoff Exponencial)
    # -----------------------------------------------------------------------
    def verify_request(self, request_id: str, progress_callback=None, max_attempts: int | None = None) -> dict:
        """
        Espera con backoff exponencial hasta que el SAT confirme que el
        paquete está listo para descargar.

        Args:
            request_id: ID obtenido en la etapa de solicitud

        Returns:
            dict con claves:
                status (str): estado final ("Finished", "InProgress", etc.)
                package_ids (list[str]): lista de IDs de paquetes para descargar
                packages_count (int): número de paquetes
                cfdis_count (int): número de CFDIs en el paquete

        Raises:
            SatVerifyError: si se agota el tiempo o hay error del SAT
        """
        token = self.authenticate()
        rfc = self._creds["rfc_receptor"]
        wait = POLL_INITIAL_WAIT

        attempts_limit = max_attempts or POLL_MAX_ATTEMPTS
        logger.info("Verificando solicitud SAT: %s (polling hasta %d intentos)", request_id, attempts_limit)

        for attempt in range(1, attempts_limit + 1):
            try:
                result = self._verify_once(token, request_id, rfc)
                status_code = result.get("status_code", "")
                status = result.get("status", "")
                package_ids = result.get("package_ids", [])
                if progress_callback:
                    progress_callback({
                        "stage": "verify",
                        "attempt": attempt,
                        "status_code": status_code,
                        "status": status,
                        "package_ids": package_ids,
                        "packages_count": len(package_ids),
                        "cfdis_count": result.get("cfdis_count", 0),
                    })

                logger.debug(
                    "Intento %d/%d — status_code=%s packages=%d",
                    attempt, attempts_limit, status_code, len(package_ids)
                )

                # Estados finales:
                # - Backend manual/zeep: 3000 listo, 5000 sin datos
                # - cfdiclient/SAT: estado_solicitud 3 terminada
                if status_code in ("3000", "5000", "3") or status in ("Finished", "Terminada"):
                    if not package_ids and status_code == "5000":
                        logger.info("SAT informa: no hay facturas en el rango solicitado.")
                    elif package_ids:
                        logger.info("Paquetes listos: %d paquete(s)", len(package_ids))
                    return {
                        "status": status or status_code,
                        "package_ids": package_ids,
                        "packages_count": len(package_ids),
                        "cfdis_count": result.get("cfdis_count", 0),
                    }

                # Estados en proceso:
                # - Backend manual/zeep: 2000/1003/1004
                # - cfdiclient/SAT: 1 aceptada, 2 en proceso
                if status_code in ("2000", "1003", "1004", "1", "2") or status in ("InProgress", "EnProceso"):
                    logger.info("SAT en proceso... esperando %.0f s (intento %d)", wait, attempt)
                    time.sleep(wait)
                    wait = min(wait * POLL_BACKOFF_FACTOR, POLL_MAX_WAIT)
                    # Renovar token si está próximo a expirar
                    token = self.authenticate()
                    continue

                # Algunos SAT devuelven un 0 temporal o un error no controlado
                # antes de estabilizar el estado de la solicitud.
                if status_code == "0" or "error no controlado" in str(status).lower() or "token invalido" in str(status).lower():
                    logger.info("SAT devolvió estado transitorio '%s'. Reintentando en %.0f s (intento %d)", status, wait, attempt)
                    time.sleep(wait)
                    wait = min(wait * POLL_BACKOFF_FACTOR, POLL_MAX_WAIT)
                    token = self.authenticate()
                    continue

                # Código de error del SAT
                raise SatVerifyError(
                    f"SAT devolvió estado inesperado: {status_code} - {status}. "
                    f"Solicitud: {request_id}"
                )

            except SatVerifyError:
                raise
            except Exception as exc:
                logger.warning("Error en verificación intento %d: %s", attempt, exc)
                if attempt >= attempts_limit:
                    raise SatVerifyError(
                        f"Se agotaron los {attempts_limit} intentos de verificación. "
                        f"Último error: {exc}"
                    ) from exc
                time.sleep(wait)
                wait = min(wait * POLL_BACKOFF_FACTOR, POLL_MAX_WAIT)

        raise SatVerifyError(
            f"Se agotaron los {attempts_limit} intentos sin respuesta definitiva del SAT."
        )

    def _verify_once(self, token, request_id, rfc):
        """Realiza una única llamada de verificación al SAT."""
        try:
            if self._backend == "cfdiclient":
                from cfdiclient import VerificaSolicitudDescarga

                verificacion = VerificaSolicitudDescarga(self._get_cfdiclient_fiel(), verify=True, timeout=30)
                result = verificacion.verificar_descarga(token, rfc, request_id)
                return {
                    "status_code": str(result.get("estado_solicitud", "") or ""),
                    "status": str(result.get("mensaje", "") or result.get("codigo_estado_solicitud", "") or ""),
                    "package_ids": list(result.get("paquetes", [])),
                    "cfdis_count": int(result.get("numero_cfdis", 0) or 0),
                }
            else:
                import zeep
                client = zeep.Client(f"{SAT_VERIFY_URL}?wsdl")
                response = client.service.VerificaSolicitudDescarga(
                    solicitud={"IdSolicitud": request_id, "RfcSolicitante": rfc},
                    _soapheaders={"Authorization": f"Bearer {token}"},
                )
                pkg_ids = []
                if hasattr(response, "IdsPaquetes") and response.IdsPaquetes:
                    pkg_ids = list(response.IdsPaquetes.IdPaquete or [])
                return {
                    "status_code": str(getattr(response, "CodEstatus", "")),
                    "status": str(getattr(response, "EstadoSolicitud", "")),
                    "package_ids": [str(p) for p in pkg_ids],
                    "cfdis_count": int(getattr(response, "NumeroCFDIs", 0) or 0),
                }
        except Exception as exc:
            raise SatVerifyError(f"Error en llamada de verificación: {exc}") from exc

    # -----------------------------------------------------------------------
    # ETAPA 4: Descarga de Paquetes
    # -----------------------------------------------------------------------
    def download_package(self, package_id: str) -> bytes:
        """
        Descarga el ZIP de XMLs de un paquete SAT.

        Args:
            package_id: ID de paquete obtenido en la etapa de verificación

        Returns:
            bytes: contenido del ZIP con los XMLs

        Raises:
            SatDownloadError: si la descarga falla
        """
        token = self.authenticate()
        rfc = self._creds["rfc_receptor"]

        logger.info("Descargando paquete SAT: %s", package_id)

        try:
            if self._backend == "cfdiclient":
                from cfdiclient import DescargaMasiva

                descarga = DescargaMasiva(self._get_cfdiclient_fiel(), verify=True, timeout=60)
                response = descarga.descargar_paquete(token, rfc, package_id)
                encoded = response.get("paquete_b64") if response else None
                if not encoded:
                    raise SatDownloadError(f"Paquete vacío devuelto por SAT para ID: {package_id}")
                zip_bytes = base64.b64decode(encoded)
            else:
                import zeep
                client = zeep.Client(f"{SAT_DOWNLOAD_URL}?wsdl")
                response = client.service.DescargarPaquete(
                    paquete={"IdPaquete": package_id, "RfcSolicitante": rfc},
                    _soapheaders={"Authorization": f"Bearer {token}"},
                )
                encoded = getattr(response, "Paquete", None)
                if not encoded:
                    raise SatDownloadError(f"Paquete vacío devuelto por SAT para ID: {package_id}")
                zip_bytes = base64.b64decode(encoded)

            if not zip_bytes:
                raise SatDownloadError(f"ZIP descargado está vacío para paquete: {package_id}")

            logger.info("Paquete descargado: %s (%.1f KB)", package_id, len(zip_bytes) / 1024)
            return zip_bytes

        except SatDownloadError:
            raise
        except Exception as exc:
            raise SatDownloadError(f"Error al descargar paquete {package_id}: {exc}") from exc

    def extract_xmls_from_zip(self, zip_bytes: bytes) -> list[dict]:
        """
        Extrae los archivos XML del ZIP descargado del SAT.

        Args:
            zip_bytes: contenido binario del ZIP

        Returns:
            list de dict con claves: filename (str), content (bytes)
        """
        xmls = []
        try:
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                for item in zf.infolist():
                    if item.is_dir():
                        continue
                    name = item.filename
                    if name.startswith("__MACOSX/") or name.endswith(".DS_Store"):
                        continue
                    if name.lower().endswith(".xml"):
                        content = zf.read(item)
                        xmls.append({
                            "filename": Path(name).name,
                            "content": content,
                        })
        except zipfile.BadZipFile as exc:
            logger.error("El paquete SAT no es un ZIP válido: %s", exc)
        logger.info("XMLs extraídos del paquete: %d", len(xmls))
        return xmls

    # -----------------------------------------------------------------------
    # Flujo Completo Orquestado
    # -----------------------------------------------------------------------
    def execute_full_flow(
        self,
        date_from: str,
        date_to: str,
        request_type: str = "received",
        progress_callback=None,
        existing_request_id: str | None = None,
    ) -> dict:
        """
        Ejecuta el flujo completo de descarga masiva SAT de extremo a extremo:
        Autenticación → Solicitud → Polling → Descarga → Extracción XMLs

        Args:
            date_from:    Fecha inicio (YYYY-MM-DD)
            date_to:      Fecha fin    (YYYY-MM-DD)
            request_type: "received" (recibidas) o "issued" (emitidas)

        Returns:
            dict con claves:
                request_id (str):       ID asignado por el SAT
                packages_count (int):   número de paquetes descargados
                xmls (list[dict]):      lista de {filename, content} para importar
                error (str|None):       mensaje de error si algo falló
                status (str):           "ok", "no_data", "error"
        """
        started_at = datetime.now(timezone.utc).isoformat()
        result = {
            "request_id": None,
            "packages_count": 0,
            "xmls": [],
            "download_errors": [],
            "error": None,
            "status": "ok",
            "started_at": started_at,
        }

        try:
            # Etapa 1 & 2: Autenticación + Solicitud
            if progress_callback:
                progress_callback({"stage": "connecting", "message": "Autenticando FIEL y enviando solicitud al SAT."})
            request_id = (existing_request_id or "").strip()
            if request_id:
                logger.info("Reanudando solicitud SAT existente: %s", request_id)
                if progress_callback:
                    progress_callback({
                        "stage": "requested",
                        "request_id": request_id,
                        "message": "Reanudando solicitud SAT previamente aceptada.",
                    })
            else:
                request_id = self.request_download(date_from, date_to, request_type)
            result["request_id"] = request_id
            if progress_callback and not existing_request_id:
                progress_callback({"stage": "requested", "request_id": request_id, "message": "Solicitud aceptada por el SAT."})

            # Etapa 3: Polling de verificación
            verify_result = self.verify_request(request_id, progress_callback=progress_callback)
            result["packages_count"] = verify_result["packages_count"]
            if progress_callback:
                progress_callback({
                    "stage": "verified",
                    "request_id": request_id,
                    "packages_count": verify_result["packages_count"],
                    "cfdis_count": verify_result.get("cfdis_count", 0),
                    "message": "Solicitud verificada por el SAT.",
                })

            if not verify_result["package_ids"]:
                logger.info("No hay paquetes disponibles para el rango solicitado.")
                result["status"] = "no_data"
                return result

            # Etapa 4: Descarga de todos los paquetes
            all_xmls = []
            download_errors = []
            for pkg_id in verify_result["package_ids"]:
                try:
                    if progress_callback:
                        progress_callback({"stage": "downloading", "package_id": pkg_id, "message": f"Descargando paquete {pkg_id}."})
                    zip_bytes = self.download_package(pkg_id)
                    xmls = self.extract_xmls_from_zip(zip_bytes)
                    all_xmls.extend(xmls)
                    if progress_callback:
                        progress_callback({"stage": "package_done", "package_id": pkg_id, "xmls_count": len(xmls), "message": f"Paquete procesado: {len(xmls)} XMLs."})
                    logger.info("Paquete %s: %d XMLs extraídos", pkg_id, len(xmls))
                except SatDownloadError as exc:
                    logger.error("Error descargando paquete %s: %s", pkg_id, exc)
                    download_errors.append({"package_id": pkg_id, "error": str(exc)})
                    # Continuar con el siguiente paquete aunque uno falle

            result["xmls"] = all_xmls
            result["download_errors"] = download_errors
            result["status"] = "ok"
            logger.info("Flujo SAT completado: %d XMLs totales", len(all_xmls))

        except SatConfigError as exc:
            result["error"] = f"Configuración FIEL incompleta: {exc}"
            result["status"] = "error"
            logger.error("Error de configuración SAT: %s", exc)
        except SatAuthError as exc:
            result["error"] = f"Error de autenticación FIEL: {exc}"
            result["status"] = "error"
            logger.error("Error de autenticación SAT: %s", exc)
        except SatRequestError as exc:
            result["error"] = f"Error al solicitar descarga: {exc}"
            result["status"] = "error"
            logger.error("Error de solicitud SAT: %s", exc)
        except SatVerifyError as exc:
            result["error"] = f"Error verificando estado: {exc}"
            result["status"] = "error"
            logger.error("Error de verificación SAT: %s", exc)
        except Exception as exc:
            result["error"] = f"Error inesperado: {exc}"
            result["status"] = "error"
            logger.exception("Error inesperado en flujo SAT")

        return result
