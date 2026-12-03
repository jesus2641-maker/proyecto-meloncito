"""
Utilidades para Cloudinary — Subida y eliminación de imágenes de productos y categorías.

Centraliza la configuración del SDK de Cloudinary a partir de `Config` y ofrece
funciones seguras que validan credenciales, extensiones permitidas, magic bytes
reales y capturan excepciones para no interrumpir el flujo de la aplicación web.
"""
import logging
import cloudinary
import cloudinary.uploader
from config import Config

# Logger del módulo para registrar advertencias de configuración y errores de red/SDK
logger = logging.getLogger(__name__)

# Extensiones permitidas para imágenes de catálogo/categorías
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}


def configure_cloudinary():
    """
    Configura el SDK global de Cloudinary con las credenciales del entorno.

    Lee `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY` y `CLOUDINARY_API_SECRET`
    desde la clase `Config`. Debe invocarse antes de realizar operaciones con
    `cloudinary.uploader`.
    """
    cloudinary.config(
        cloud_name=Config.CLOUDINARY_CLOUD_NAME,
        api_key=Config.CLOUDINARY_API_KEY,
        api_secret=Config.CLOUDINARY_API_SECRET
    )


def validar_archivo_imagen(file):
    """
    Valida extensión, contenido no vacío y magic bytes reales de una imagen.

    Formatos soportados:
    - JPG / JPEG: cabecera `FF D8 FF`
    - PNG: cabecera `89 50 4E 47` (`\\x89PNG`)
    - WEBP: cabecera `RIFF....WEBP`

    Args:
        file (werkzeug.datastructures.FileStorage | BinaryIO): Archivo recibido.

    Returns:
        tuple[bool, str | None]: `(True, None)` si es válido, o `(False, mensaje)`
            con explicación clara en español.
    """
    if not file or not hasattr(file, "filename") or not file.filename:
        return False, "No se seleccionó ningún archivo de imagen."

    file_ext = file.filename.rsplit(".", 1)[1].lower() if "." in file.filename else ""
    if file_ext not in ALLOWED_IMAGE_EXTENSIONS:
        return False, "Formato de imagen no permitido. Usa JPG, JPEG, PNG o WEBP."

    # Leemos los primeros 16 bytes ("magic bytes" o firma binaria) y rebobinamos el puntero a 0
    # para que `cloudinary.uploader.upload` pueda leer el archivo completo desde el inicio.
    stream = getattr(file, "stream", file)
    try:
        if hasattr(stream, "seek"):
            stream.seek(0)
        cabecera = stream.read(16)
        if hasattr(stream, "seek"):
            stream.seek(0)
    except Exception:
        logger.exception("Error leyendo el contenido del archivo de imagen")
        return False, "No se pudo leer el archivo de imagen."

    if not cabecera:
        return False, "El archivo de imagen está vacío."

    # Verificamos la firma binaria real para evitar que suban otro tipo de archivo renombrado a .jpg/.png
    es_jpeg = cabecera.startswith(b"\xFF\xD8\xFF")
    es_png = cabecera.startswith(b"\x89PNG")
    es_webp = len(cabecera) >= 12 and cabecera[:4] == b"RIFF" and cabecera[8:12] == b"WEBP"

    if file_ext in ("jpg", "jpeg") and not es_jpeg:
        return False, "El archivo no corresponde a una imagen JPEG válida."
    if file_ext == "png" and not es_png:
        return False, "El archivo no corresponde a una imagen PNG válida."
    if file_ext == "webp" and not es_webp:
        return False, "El archivo no corresponde a una imagen WEBP válida."

    return True, None


def upload_image(file, folder="beerhouse"):
    """
    Sube una imagen a Cloudinary validando previamente credenciales, extensión y magic bytes.

    Args:
        file (werkzeug.datastructures.FileStorage): Objeto archivo recibido desde
            un formulario Flask (`request.files[...]`).
        folder (str): Carpeta destino en Cloudinary para organizar los recursos
            (por defecto `"beerhouse"`).

    Returns:
        dict | None: Diccionario con `'secure_url'` (URL HTTPS pública) y
            `'public_id'` (identificador para futuras eliminaciones), o `None` si
            faltan credenciales, el archivo es inválido o falla la subida.
    """
    try:
        # Verificar que las tres credenciales obligatorias estén definidas en la configuración
        if not Config.CLOUDINARY_CLOUD_NAME or not Config.CLOUDINARY_API_KEY or not Config.CLOUDINARY_API_SECRET:
            logger.warning("Credenciales de Cloudinary no configuradas en .env")
            return None

        # Validar extensión, no vacío y magic bytes antes de abrir conexión con Cloudinary
        es_valido, mensaje_error = validar_archivo_imagen(file)
        if not es_valido:
            logger.warning("Archivo de imagen rechazado: %s", mensaje_error)
            return None

        # Inicializamos la configuración del SDK con las credenciales vigentes
        configure_cloudinary()

        # Subir imagen a Cloudinary restringiendo también los formatos aceptados en el servidor remoto
        result = cloudinary.uploader.upload(
            file,
            folder=folder,
            allowed_formats=["jpg", "jpeg", "png", "webp"],
            resource_type="image"
        )

        # Devolvemos únicamente los campos necesarios para persistir en la BD
        return {
            "secure_url": result.get("secure_url"),
            "public_id": result.get("public_id")
        }

    except Exception:
        # Registramos la traza completa ante cualquier fallo de red, cuota o SDK
        logger.exception("Error al subir imagen a Cloudinary")
        return None


def delete_image(public_id):
    """
    Elimina una imagen almacenada en Cloudinary usando su `public_id`.

    Args:
        public_id (str): Identificador público único asignado por Cloudinary
            al momento de la subida.

    Returns:
        bool: `True` si Cloudinary confirmó la eliminación (`result == 'ok'`),
            `False` si el ID está vacío, no existe o ocurrió un error.
    """
    try:
        # Aseguramos que el SDK esté configurado antes de llamar a `destroy`
        # NOTA: A diferencia de `upload_image`, aquí no se verifica previamente si las variables
        # `CLOUDINARY_*` están vacías; si faltan, el SDK lanzará excepción y caerá en el `except` devolviendo False.
        configure_cloudinary()

        if not public_id:
            return False

        # Solicitamos la destrucción del recurso de tipo imagen en Cloudinary
        result = cloudinary.uploader.destroy(public_id, resource_type="image")
        return result.get("result") == "ok"

    except Exception:
        logger.exception("Error al eliminar imagen de Cloudinary")
        return False
