/**
 * ============================================================================
 * BEER HOUSE — Modal Reutilizable de Confirmación (confirm-modal.js)
 * ============================================================================
 * ¿Qué problema resuelve en la interfaz?
 * Evita usar el cuadro nativo `window.confirm()` del navegador (que bloquea la
 * pestaña y rompe la estética oscura/dorada de Beer House) cuando el usuario
 * intenta ejecutar una acción delicada o irreversible, como cancelar un pedido
 * o eliminar una dirección o método de pago guardado.
 *
 * ¿En qué plantillas se usa?
 * - Se carga globalmente en `app/templates/base.html` junto con el fragmento
 *   HTML `app/templates/components/confirm_modal.html` (`#confirmModal`).
 * - Se invoca mediante `showConfirm(...)` en vistas del cliente como:
 *   - `app/templates/cuenta/direcciones.html` (eliminar dirección)
 *   - `app/templates/cuenta/metodos_pago.html` (eliminar método de pago)
 *   - `app/templates/pagos/paypal.html` (cancelar pedido y liberar stock)
 *
 * // NOTA: En `app/templates/admin/base_admin.html` NO se importa este archivo,
 * // sino que existe una copia inline muy parecida de `showConfirm` y `#confirmModal`
 * // para las tablas del panel administrador (categorías, productos, variantes, etc.).
 * ============================================================================
 */

// Variable global que guarda temporalmente la función (callback) que debe
// ejecutarse solo si el usuario presiona el botón de confirmar en el modal.
let confirmCallback = null;

/**
 * Abre el modal de confirmación personalizado con un título y mensaje dinámicos.
 * Por ejemplo, en formularios peligrosos se pasa como `callback` una función
 * que hace `.submit()` al formulario correspondiente únicamente al confirmar.
 *
 * // NOTA: Esta función actualiza `#confirmTitle` y `#confirmMessage`, pero no
 * // cambia el texto del botón `#confirmOk` (que en `components/confirm_modal.html`
 * // dice de forma fija "Sí, cancelar pedido" incluso al eliminar direcciones o pagos).
 *
 * @param {string} title - Título que se mostrará en el encabezado del modal.
 * @param {string} message - Explicación de la acción que el usuario va a confirmar.
 * @param {Function} callback - Función a ejecutar si el usuario acepta.
 */
function showConfirm(title, message, callback) {
    // Buscamos en el DOM el contenedor del modal y sus textos internos
    const modal = document.getElementById('confirmModal');
    const titleEl = document.getElementById('confirmTitle');
    const messageEl = document.getElementById('confirmMessage');
    // Validación defensiva: si la plantilla actual no incluyó el HTML del modal, salimos sin error
    if (!modal || !titleEl || !messageEl) return;

    // Usamos textContent (y no innerHTML) para insertar texto plano de forma segura
    titleEl.textContent = title;
    messageEl.textContent = message;
    // La clase CSS 'modal-open' hace visible el overlay con transición suave
    modal.classList.add('modal-open');
    // Guardamos la acción pendiente hasta que el usuario decida confirmar o cancelar
    confirmCallback = callback;
}

// Esperamos a que todo el HTML esté cargado antes de enlazar los eventos de cierre y confirmación
document.addEventListener('DOMContentLoaded', function() {
    // Referencias a los elementos interactivos del modal
    const modal = document.getElementById('confirmModal');
    const cancelBtn = document.getElementById('confirmCancel');
    const okBtn = document.getElementById('confirmOk');
    // Si alguno no existe en la página actual, detenemos la configuración de listeners
    if (!modal || !cancelBtn || !okBtn) return;

    /**
     * Cierra visualmente el modal quitando la clase 'modal-open' y limpia el
     * callback guardado para evitar que una acción vieja se dispare por accidente.
     */
    function closeConfirmModal() {
        modal.classList.remove('modal-open');
        confirmCallback = null;
    }

    // Listener 1: Si el usuario hace clic en "Volver" / "Cancelar", solo cerramos el modal
    cancelBtn.addEventListener('click', closeConfirmModal);

    // Listener 2: Si el usuario confirma la acción en el botón principal (#confirmOk)
    okBtn.addEventListener('click', function() {
        // Copiamos la referencia antes de cerrar, porque closeConfirmModal() limpia confirmCallback
        const cb = confirmCallback;
        closeConfirmModal();
        // Verificamos que realmente sea una función antes de ejecutarla (ej. enviar el form)
        if (typeof cb === 'function') {
            cb();
        }
    });

    // Listener 3: Cerrar el modal si el usuario hace clic afuera de la tarjeta (en el fondo oscuro)
    modal.addEventListener('click', function(e) {
        // e.target === modal garantiza que el clic fue en el overlay y no dentro de .modal-container
        if (e.target === modal) {
            closeConfirmModal();
        }
    });

    // Listener 4: Accesibilidad con teclado — permite cerrar el modal presionando la tecla Escape
    document.addEventListener('keydown', function(e) {
        if (e.key === 'Escape' && modal.classList.contains('modal-open')) {
            closeConfirmModal();
        }
    });
});
