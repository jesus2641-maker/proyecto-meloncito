/**
 * ============================================================================
 * BEER HOUSE — Sistema Unificado de Notificaciones y Validaciones (notifications.js)
 * ============================================================================
 * ¿Qué problema resuelve en la interfaz?
 * Unifica la retroalimentación visual al usuario en toda la aplicación para que
 * tanto los mensajes `flash()` que vienen del backend Flask como las alertas
 * dinámicas de JavaScript y los errores de formularios HTML5 se vean con el
 * mismo diseño oscuro/dorado de Beer House en lugar de cuadros nativos dispares:
 *   1. Notificaciones flotantes tipo Toast (`showNotification`) con barra de
 *      progreso animada y pausa automática al pasar el cursor.
 *   2. Hidratación de mensajes Flash renderizados por Jinja (`initServerFlashes`),
 *      agregándoles icono SVG, botón de cierre y temporizador de auto-ocultado.
 *   3. Reemplazo de los globos nativos de validación HTML5 por tooltips propios
 *      (`.bh-validation-tooltip`) posicionados dinámicamente junto al campo inválido.
 *   4. Redefinición de `window.alert` para mostrar un toast sin bloquear la página.
 *
 * ¿En qué plantillas se usa?
 * - `app/templates/base.html` (todo el sitio público del cliente)
 * - `app/templates/admin/base_admin.html` (panel de Administrador, ej. compras y proveedores)
 * - `app/templates/trabajador/base_trabajador.html` (panel de Trabajador)
 * - Invocado directamente vía `showNotification(...)` en `admin/compras/formulario.html`,
 *   `admin/proveedores/index.html` y `pagos/paypal.html`.
 *
 * // NOTA: Las pantallas independientes de mayoría de edad (`edad/verificar_edad.html` y
 * // `edad/acceso_restringido.html`) no heredan de `base.html` y no cargan este script.
 * // NOTA: Aunque el diseño contempla clases `.is-invalid` y `.is-valid` en CSS, este
 * // archivo solo asigna y limpia `.is-invalid` (nunca aplica `.is-valid`).
 * ============================================================================
 */

// IIFE en modo estricto para encapsular el estado interno (tooltips activos, helpers, etc.)
(function () {
    'use strict';

    /**
     * Estandariza los distintos nombres de categoría que pueden enviar Flask/Bootstrap
     * (como 'danger', 'critical', 'warn', 'ok') a las 4 categorías visuales soportadas:
     * 'success', 'error', 'warning' o 'info'.
     * @param {string} type - Categoría original recibida.
     * @returns {string} Categoría normalizada.
     */
    function normalizeType(type) {
        if (!type) return 'info';
        const t = String(type).toLowerCase().trim();
        if (t === 'danger' || t === 'critical' || t === 'err') return 'error';
        if (t === 'warn') return 'warning';
        if (t === 'ok') return 'success';
        return ['success', 'error', 'warning', 'info'].includes(t) ? t : 'info';
    }

    /**
     * Devuelve el código SVG del icono correspondiente a cada tipo de notificación
     * (check verde para éxito, exclamación para error/advertencia, 'i' para información).
     * @param {string} type - Categoría normalizada ('success', 'error', 'warning', 'info').
     * @returns {string} Cadena HTML con el elemento `<svg>`.
     */
    function getNotificationIconSvg(type) {
        switch (type) {
            case 'success':
                return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"></path><polyline points="22 4 12 14.01 9 11.01"></polyline></svg>';
            case 'error':
                return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>';
            case 'warning':
                return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>';
            case 'info':
            default:
                return '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>';
        }
    }

    /**
     * Busca el contenedor fijo donde se apilan los toasts en la esquina superior derecha.
     * Si la plantilla Jinja no renderizó `#notification-container` ni `.flash-messages`,
     * lo crea dinámicamente en el `document.body` con soporte `aria-live="polite"`.
     * @returns {HTMLElement} Contenedor de notificaciones.
     */
    function getNotificationContainer() {
        let container = document.getElementById('notification-container');
        if (!container) {
            container = document.querySelector('.flash-messages');
        }
        if (!container) {
            container = document.createElement('div');
            container.id = 'notification-container';
            container.className = 'notification-container flash-messages';
            container.setAttribute('aria-live', 'polite');
            document.body.appendChild(container);
        }
        return container;
    }

    /**
     * Crea y muestra en pantalla una notificación flotante (toast) desde JavaScript.
     * Incluye icono, botón de cierre manual, barra inferior de cuenta regresiva y
     * pausa inteligente cuando el usuario acerca el mouse para leer.
     *
     * @param {string} message - Texto del mensaje a mostrar.
     * @param {string} type - 'success', 'error', 'danger', 'warning', 'info'.
     * @param {number} duration - Duración en milisegundos antes de cerrarse (0 = fijo).
     * @returns {HTMLElement|null} El nodo DOM del toast creado, o `null` si no hay mensaje.
     */
    function showNotification(message, type = 'info', duration = 5000) {
        if (!message) return null;
        const normType = normalizeType(type);
        const container = getNotificationContainer();

        // Construimos la tarjeta del toast y definimos el rol ARIA según la urgencia
        const toast = document.createElement('div');
        toast.className = `custom-notification custom-notification-${normType} flash-message flash-${normType}`;
        toast.setAttribute('role', normType === 'error' ? 'alert' : 'status');

        // NOTA: `message` se inserta mediante template literal dentro de `innerHTML`; si en un
        // futuro se pasara texto sin escapar proveniente de un usuario externo, habría riesgo XSS.
        toast.innerHTML = `
            <div class="notification-content">
                <div class="notification-icon">${getNotificationIconSvg(normType)}</div>
                <div class="notification-message">${message}</div>
                <button type="button" class="notification-close flash-close" aria-label="Cerrar notificación">
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                        <line x1="18" y1="6" x2="6" y2="18"></line>
                        <line x1="6" y1="6" x2="18" y2="18"></line>
                    </svg>
                </button>
            </div>
            ${duration > 0 ? '<div class="notification-progress"></div>' : ''}
        `;

        // Variables para controlar el temporizador y calcular cuánto tiempo falta al pausar en hover
        const closeBtn = toast.querySelector('.notification-close');
        let closeTimeout = null;
        let remainingTime = duration;
        let startTime = Date.now();

        /**
         * Activa la animación CSS de salida (`.closing`) y tras 300ms elimina el nodo del DOM.
         */
        function dismissToast() {
            if (toast.classList.contains('closing')) return;
            toast.classList.add('closing');
            setTimeout(() => {
                if (toast.parentElement) toast.remove();
            }, 300);
        }

        // Listener para cerrar manualmente con el botón "X"
        if (closeBtn) {
            closeBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                dismissToast();
            });
        }

        // Si tiene auto-cierre (duration > 0), animamos la barra inferior de ancho 100% a 0%
        const progressEl = toast.querySelector('.notification-progress');
        if (duration > 0) {
            if (progressEl) {
                progressEl.style.transition = `transform ${duration}ms linear`;
                // requestAnimationFrame asegura que el navegador pinte el estado inicial antes de animar
                requestAnimationFrame(() => {
                    progressEl.style.transform = 'scaleX(0)';
                });
            }

            closeTimeout = setTimeout(dismissToast, duration);

            // Pausar cuenta regresiva y congelar la barra en su punto exacto cuando entra el mouse
            toast.addEventListener('mouseenter', () => {
                clearTimeout(closeTimeout);
                remainingTime -= (Date.now() - startTime);
                if (progressEl) {
                    const computed = window.getComputedStyle(progressEl).transform;
                    progressEl.style.transition = 'none';
                    progressEl.style.transform = computed;
                }
            });

            // Reanudar la cuenta regresiva por el tiempo restante cuando el mouse sale del toast
            toast.addEventListener('mouseleave', () => {
                if (remainingTime > 0) {
                    startTime = Date.now();
                    if (progressEl) {
                        progressEl.style.transition = `transform ${remainingTime}ms linear`;
                        progressEl.style.transform = 'scaleX(0)';
                    }
                    closeTimeout = setTimeout(dismissToast, remainingTime);
                } else {
                    dismissToast();
                }
            });
        }

        container.appendChild(toast);
        return toast;
    }

    /* =====================================================
       SISTEMA DE TOOLTIPS DE VALIDACIÓN HTML5 PERSONALIZADOS
       ===================================================== */
    // Guardamos referencias al único tooltip de validación visible en cada momento y su input asociado
    let activeTooltip = null;
    let activeInput = null;

    /**
     * Elimina del DOM el tooltip de error activo y quita el borde rojo (`.is-invalid`) del campo.
     */
    function removeValidationTooltip() {
        if (activeTooltip) {
            activeTooltip.remove();
            activeTooltip = null;
        }
        if (activeInput) {
            activeInput.classList.remove('is-invalid');
            activeInput = null;
        }
    }

    /**
     * Calcula las coordenadas `top` y `left` (respecto a la ventana) para colocar
     * el tooltip justo debajo del campo inválido, o arriba si no hay espacio abajo,
     * evitando que se salga por los bordes laterales en pantallas pequeñas.
     * @param {HTMLElement} input - Campo de formulario inválido.
     * @param {HTMLElement} tooltip - Elemento flotante `.bh-validation-tooltip`.
     */
    function positionTooltip(input, tooltip) {
        if (!input || !tooltip) return;
        const rect = input.getBoundingClientRect();
        const tooltipRect = tooltip.getBoundingClientRect();

        const spaceBelow = window.innerHeight - rect.bottom;
        const spaceAbove = rect.top;

        // Por defecto se ubica 8px debajo del input; si choca con el borde inferior, sube arriba
        let placement = 'bottom';
        let top = rect.bottom + 8;

        if (spaceBelow < (tooltipRect.height + 16) && spaceAbove > spaceBelow) {
            placement = 'top';
            top = rect.top - tooltipRect.height - 8;
        }

        // Alinear a la izquierda del input, respetando un margen mínimo de 16px en el viewport
        let left = rect.left;
        const maxLeft = window.innerWidth - tooltipRect.width - 16;
        if (left > maxLeft) left = maxLeft;
        if (left < 16) left = 16;

        tooltip.className = `bh-validation-tooltip placement-${placement}`;
        tooltip.style.top = `${Math.round(top)}px`;
        tooltip.style.left = `${Math.round(left)}px`;

        // Ajustar la flecha triangular para que apunte hacia el inicio del input
        const arrow = tooltip.querySelector('.bh-validation-tooltip-arrow');
        if (arrow) {
            const arrowLeft = Math.max(14, Math.min(rect.left + 24 - left, tooltipRect.width - 24));
            arrow.style.left = `${Math.round(arrowLeft)}px`;
        }
    }

    /**
     * Construye y muestra el tooltip de validación personalizado sobre un campo específico,
     * marcándolo con `.is-invalid` y escuchando cambios en tiempo real hasta que sea válido.
     * @param {HTMLInputElement|HTMLSelectElement|HTMLTextAreaElement} input - Campo con error.
     * @param {string} [customMessage] - Mensaje opcional para sobrescribir `input.validationMessage`.
     */
    function showValidationTooltip(input, customMessage) {
        // Primero cerramos cualquier tooltip anterior para que nunca haya dos superpuestos
        removeValidationTooltip();

        const message = customMessage || input.validationMessage || 'Este campo es obligatorio o contiene un formato no válido.';
        if (!message) return;

        input.classList.add('is-invalid');
        activeInput = input;

        const tooltip = document.createElement('div');
        tooltip.className = 'bh-validation-tooltip placement-bottom';
        tooltip.setAttribute('role', 'alert');
        tooltip.setAttribute('aria-live', 'assertive');

        // NOTA: Aquí `message` también se interpola en `innerHTML` (mientras que al actualizarlo
        // en `onUserChange` más abajo sí se usa `textContent`).
        tooltip.innerHTML = `
            <div class="bh-validation-tooltip-arrow"></div>
            <div class="bh-validation-tooltip-icon">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                    <circle cx="12" cy="12" r="10"></circle>
                    <line x1="12" y1="8" x2="12" y2="12"></line>
                    <line x1="12" y1="16" x2="12.01" y2="16"></line>
                </svg>
            </div>
            <div class="bh-validation-tooltip-text">${message}</div>
        `;

        document.body.appendChild(tooltip);
        activeTooltip = tooltip;

        positionTooltip(input, tooltip);

        // Listener reactivo: actualiza o cierra el tooltip apenas el usuario corrige el dato
        function onUserChange() {
            if (input.checkValidity()) {
                removeValidationTooltip();
                input.removeEventListener('input', onUserChange);
                input.removeEventListener('change', onUserChange);
            } else if (activeTooltip) {
                const textEl = activeTooltip.querySelector('.bh-validation-tooltip-text');
                if (textEl && input.validationMessage) {
                    textEl.textContent = input.validationMessage;
                    positionTooltip(input, activeTooltip);
                }
            }
        }

        input.addEventListener('input', onUserChange);
        input.addEventListener('change', onUserChange);
    }

    // Interceptar el evento nativo 'invalid' en fase de captura (`true`) porque el evento
    // 'invalid' no hace bubbling; así sustituimos el globo nativo en cualquier formulario
    document.addEventListener('invalid', function (e) {
        const el = e.target;
        if (!el || !el.form) return;

        // Suprimir el popup nativo del navegador (Chrome/Edge/Firefox)
        e.preventDefault();

        // Si un formulario tiene varios campos vacíos, enfocamos y mostramos el tooltip
        // únicamente en el primer campo inválido para no saturar al usuario
        const firstInvalid = el.form.querySelector(':invalid');
        if (el === firstInvalid) {
            try {
                el.focus({ preventScroll: true });
                el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            } catch (_) {
                el.focus();
            }
            showValidationTooltip(el);
        }
    }, true);

    // Cerrar el tooltip de validación si el usuario presiona Escape
    document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && activeTooltip) {
            removeValidationTooltip();
        }
    });

    // Cerrar el tooltip si el usuario hace clic o toca fuera del tooltip y del input activo
    document.addEventListener('pointerdown', function (e) {
        if (activeTooltip && !activeTooltip.contains(e.target) && e.target !== activeInput) {
            removeValidationTooltip();
        }
    });

    // Recalcular posición del tooltip cuando cambia el tamaño de la ventana
    window.addEventListener('resize', function () {
        if (activeTooltip && activeInput) {
            positionTooltip(activeInput, activeTooltip);
        }
    });

    // Recalcular posición cuando el usuario hace scroll en la página o dentro de contenedores (`true`)
    window.addEventListener('scroll', function () {
        if (activeTooltip && activeInput) {
            positionTooltip(activeInput, activeTooltip);
        }
    }, true);

    // Limpiar cualquier tooltip residual cuando un formulario logra enviarse válidamente
    document.addEventListener('submit', function () {
        removeValidationTooltip();
    });

    /* =====================================================
       INICIALIZACIÓN DE MENSAJES FLASH RENDERIZADOS POR SERVIDOR
       ===================================================== */
    /**
     * Toma los mensajes `flash()` que Flask renderizó en el HTML inicial al cargar la vista
     * y los convierte en notificaciones interactivas: les inyecta el icono SVG según su
     * categoría, activa el botón de cerrar y programa su auto-cierre en 5 segundos.
     *
     * // NOTA: Si algún script llamara `showNotification()` antes de `DOMContentLoaded`,
     * // este selector `.flash-message, .custom-notification` volvería a tomar ese toast
     * // y le asignaría un segundo temporizador. Además, aquí no se anima/pausa `.notification-progress`
     * // y se asigna `closeBtn.onclick` directo en lugar de `addEventListener`.
     */
    function initServerFlashes() {
        const flashes = document.querySelectorAll('.flash-message, .custom-notification');
        flashes.forEach(flash => {
            // Asegurar icono SVG si la plantilla del servidor dejó `.notification-icon` vacío
            const iconEl = flash.querySelector('.notification-icon');
            if (iconEl && !iconEl.innerHTML.trim()) {
                let type = 'info';
                if (flash.classList.contains('flash-danger') || flash.classList.contains('flash-error') || flash.classList.contains('custom-notification-danger') || flash.classList.contains('custom-notification-error')) {
                    type = 'error';
                } else if (flash.classList.contains('flash-warning') || flash.classList.contains('custom-notification-warning')) {
                    type = 'warning';
                } else if (flash.classList.contains('flash-success') || flash.classList.contains('custom-notification-success')) {
                    type = 'success';
                }
                iconEl.innerHTML = getNotificationIconSvg(type);
            }

            // Manejo del botón "X" para descartar el mensaje flash manualmente
            const closeBtn = flash.querySelector('.notification-close, .flash-close');
            if (closeBtn) {
                closeBtn.onclick = function (e) {
                    e.stopPropagation();
                    flash.classList.add('closing');
                    setTimeout(() => flash.remove(), 300);
                };
            }

            // Auto-cierre configurable por atributo `data-auto-close` (por defecto 5000 ms)
            const autoClose = flash.getAttribute('data-auto-close') || '5000';
            const duration = parseInt(autoClose, 10);
            if (duration > 0) {
                let timer = null;
                let remaining = duration;
                let start = Date.now();

                function dismiss() {
                    flash.classList.add('closing');
                    setTimeout(() => flash.remove(), 300);
                }

                timer = setTimeout(dismiss, duration);

                // Pausar temporizador cuando el usuario pasa el cursor sobre el mensaje flash
                flash.addEventListener('mouseenter', () => {
                    clearTimeout(timer);
                    remaining -= (Date.now() - start);
                });

                // Reanudar por el tiempo restante al retirar el cursor
                flash.addEventListener('mouseleave', () => {
                    if (remaining > 0) {
                        start = Date.now();
                        timer = setTimeout(dismiss, remaining);
                    } else {
                        dismiss();
                    }
                });
            }
        });
    }

    // Inicializamos los mensajes flash apenas el documento termine de construir el DOM
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initServerFlashes);
    } else {
        initServerFlashes();
    }

    // Exponer las funciones principales en `window` para que cualquier plantilla las pueda usar,
    // y redirigir `window.alert()` al sistema de notificaciones toast de Beer House
    window.showNotification = showNotification;
    window.showValidationTooltip = showValidationTooltip;
    window.removeValidationTooltip = removeValidationTooltip;
    window.alert = function (message) {
        showNotification(message, 'info');
    };
})();
