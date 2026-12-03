/**
 * ============================================================================
 * BEER HOUSE — Menú Hamburguesa del Sitio Público (menu-movil.js)
 * ============================================================================
 * ¿Qué problema resuelve en la interfaz?
 * En pantallas móviles, tablets o cuando el usuario aplica zoom alto en el
 * navegador (ej. 175% por accesibilidad, lo que reduce el ancho efectivo a
 * menos de 1200px), los enlaces horizontales del encabezado público no caben.
 * Este script controla el botón hamburguesa (`.mobile-toggle`) para desplegar
 * u ocultar el menú de navegación (`#main-nav` / `.header .nav`), cuidando
 * los atributos de accesibilidad `aria-expanded` y el cierre con tecla `Escape`.
 *
 * ¿En qué plantillas se usa?
 * - Se incluye en `app/templates/base.html`, por lo que actúa en todas las
 *   vistas públicas del cliente (inicio, catálogo, detalle de producto,
 *   ofertas, nosotros, carrito, checkout, login/registro y mi cuenta).
 *
 * // NOTA: El corte `BREAKPOINT_MOVIL = 1200` coincide con el `@media (max-width: 1199.98px)`
 * // definido dentro de `<style>` en `base.html`, pero en `app/static/css/style.css`
 * // las reglas de `.mobile-toggle` y `.header .nav.is-open` aparecen recién en `max-width: 768px`.
 * ============================================================================
 */
// Función autoejecutable (IIFE) para encapsular variables y no contaminar `window`
(function () {
    // Ancho en píxeles a partir del cual vuelve la barra de navegación de escritorio
    const BREAKPOINT_MOVIL = 1200;

    /**
     * Busca el botón hamburguesa y el contenedor de navegación en el DOM y
     * registra todos los eventos de apertura/cierre del menú móvil.
     */
    function inicializarMenuMovil() {
        // Botón de tres líneas (hamburguesa) ubicado en el header público
        const toggleBtn = document.querySelector('.mobile-toggle');
        // Busca primero por ID (#main-nav) y como respaldo por selector de clase (.header .nav)
        const nav = document.getElementById('main-nav') || document.querySelector('.header .nav');

        // Si la página actual no tiene header público o menú, salimos sin generar errores
        if (!toggleBtn || !nav) {
            return;
        }

        /**
         * Comprueba si el menú desplegable está actualmente visible.
         * // NOTA: Revisa tanto `is-open` (clase propia del proyecto) como `show`
         * // (clase heredada de Bootstrap Collapse en `base.html`).
         */
        function estaAbierto() {
            return nav.classList.contains('is-open') || nav.classList.contains('show');
        }

        /**
         * Despliega el menú móvil agregando las clases visuales y actualizando
         * el estado accesible `aria-expanded="true"` para lectores de pantalla.
         */
        function abrirMenu() {
            // NOTA: Se agregan ambas clases ('is-open' y 'show') para mantener compatibilidad
            // con las reglas CSS inline de `base.html` (.nav.collapse.show y .nav.is-open).
            nav.classList.add('is-open');
            nav.classList.add('show');
            toggleBtn.classList.add('is-active');
            toggleBtn.setAttribute('aria-expanded', 'true');
        }

        /**
         * Oculta el menú desplegable y opcionalmente devuelve el foco del teclado
         * al botón hamburguesa (útil cuando el usuario cierra con la tecla Escape).
         * @param {boolean} devolverFoco - Si es true, enfoca nuevamente `toggleBtn`.
         */
        function cerrarMenu(devolverFoco) {
            // Si ya estaba cerrado y sincronizado en aria-expanded, evitamos trabajo innecesario
            if (!estaAbierto() && toggleBtn.getAttribute('aria-expanded') === 'false') {
                return;
            }
            nav.classList.remove('is-open');
            nav.classList.remove('show');
            toggleBtn.classList.remove('is-active');
            toggleBtn.setAttribute('aria-expanded', 'false');
            if (devolverFoco) {
                toggleBtn.focus();
            }
        }

        // Listener principal: alterna entre abrir y cerrar al pulsar el botón hamburguesa
        // NOTA: El parámetro `e` del evento click está declarado pero no se usa dentro del listener.
        toggleBtn.addEventListener('click', function (e) {
            if (estaAbierto()) {
                cerrarMenu(false);
            } else {
                abrirMenu();
            }
        });

        // Cerrar automáticamente el menú al pulsar cualquier enlace interno de navegación
        const enlaces = nav.querySelectorAll('a');
        enlaces.forEach(function (enlace) {
            enlace.addEventListener('click', function () {
                cerrarMenu(false);
            });
        });

        // Accesibilidad: cerrar con la tecla Escape y devolver el foco al botón que abrió el menú
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && estaAbierto()) {
                cerrarMenu(true);
            }
        });

        // Si el usuario agranda la ventana o reduce el zoom pasando a escritorio (>= 1200px),
        // limpiamos el estado abierto móvil para que el header vuelva a su diseño horizontal normal
        window.addEventListener('resize', function () {
            if (window.innerWidth >= BREAKPOINT_MOVIL && estaAbierto()) {
                cerrarMenu(false);
            }
        });
    }

    // Si el DOM sigue cargando esperamos a DOMContentLoaded; si ya cargó, inicializamos de inmediato
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', inicializarMenuMovil);
    } else {
        inicializarMenuMovil();
    }
})();
