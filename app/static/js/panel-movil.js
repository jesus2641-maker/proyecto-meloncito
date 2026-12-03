/**
 * ============================================================================
 * BEER HOUSE — Sidebar Móvil / Drawer de Paneles Internos (panel-movil.js)
 * ============================================================================
 * ¿Qué problema resuelve en la interfaz?
 * En los paneles internos (Administrador y Trabajador), el menú lateral fijo
 * (`.admin-sidebar`) ocuparía demasiado espacio horizontal en tablets y móviles
 * (`<= 1024px`). Este script lo transforma en un panel lateral deslizable
 * tipo cajón (*drawer* off-canvas) que se abre desde el botón `#panelMenuToggle`
 * de la barra superior móvil, oscurece el resto de la pantalla con un overlay
 * (`#panelSidebarOverlay`) y bloquea el scroll del `body` mientras está abierto.
 *
 * ¿En qué plantillas se usa?
 * - `app/templates/admin/base_admin.html` (todas las vistas del Administrador)
 * - `app/templates/trabajador/base_trabajador.html` (todas las vistas del Trabajador)
 *
 * // NOTA: Cuando el drawer está abierto en móvil no implementa una trampa de foco
 * // (focus trap), por lo que al navegar con la tecla Tab el foco puede pasar a
 * // elementos debajo del overlay oscuro.
 * ============================================================================
 */
// Función autoejecutable (IIFE) para aislar el alcance del script
(function () {
    // Ancho máximo (1024px, igual al @media de style.css) donde el sidebar funciona como drawer
    const BREAKPOINT_PANEL = 1024;

    /**
     * Localiza el botón de menú, el sidebar y el overlay oscuro de los paneles,
     * y configura los listeners de clic, teclado y cambio de tamaño de ventana.
     */
    function inicializarPanelMovil() {
        // Buscamos primero por ID y dejamos selector por clase como respaldo
        const toggleBtn = document.getElementById('panelMenuToggle') || document.querySelector('.panel-menu-toggle');
        const sidebar = document.getElementById('panel-sidebar') || document.querySelector('.admin-sidebar');
        const overlay = document.getElementById('panelSidebarOverlay') || document.querySelector('.panel-sidebar-overlay');

        // Si no existen el botón o la barra lateral en la plantilla actual, terminamos sin error
        if (!toggleBtn || !sidebar) {
            return;
        }

        /**
         * Indica si el sidebar móvil tiene activa la clase CSS `.is-open`.
         */
        function estaAbierto() {
            return sidebar.classList.contains('is-open');
        }

        /**
         * Abre el cajón lateral:
         * 1. Desliza el sidebar a la vista (`.is-open`).
         * 2. Activa la capa oscura semitransparente detrás del menú (`overlay`).
         * 3. Agrega `panel-drawer-open` al `body` para impedir el scroll de fondo.
         * 4. Actualiza `aria-expanded="true"` por accesibilidad.
         */
        function abrirDrawer() {
            sidebar.classList.add('is-open');
            if (overlay) {
                overlay.classList.add('is-open');
                overlay.setAttribute('aria-hidden', 'false');
            }
            document.body.classList.add('panel-drawer-open');
            toggleBtn.setAttribute('aria-expanded', 'true');
        }

        /**
         * Cierra el cajón lateral, oculta el overlay, rehabilita el scroll del
         * `body` y opcionalmente regresa el foco del teclado al botón que lo abrió.
         * @param {boolean} devolverFoco - Si es true, devuelve el foco a `toggleBtn`.
         */
        function cerrarDrawer(devolverFoco) {
            sidebar.classList.remove('is-open');
            if (overlay) {
                overlay.classList.remove('is-open');
                overlay.setAttribute('aria-hidden', 'true');
            }
            document.body.classList.remove('panel-drawer-open');
            toggleBtn.setAttribute('aria-expanded', 'false');
            if (devolverFoco) {
                toggleBtn.focus();
            }
        }

        // Listener 1: Abrir o cerrar el sidebar cuando el usuario toca el botón del topbar móvil
        toggleBtn.addEventListener('click', function () {
            if (estaAbierto()) {
                cerrarDrawer(false);
            } else {
                abrirDrawer();
            }
        });

        // Listener 2: Cerrar el drawer cuando el usuario toca fuera del menú (sobre el overlay oscuro)
        if (overlay) {
            overlay.addEventListener('click', function () {
                cerrarDrawer(false);
            });
        }

        // Listener 3: Cerrar el drawer al elegir una opción del menú lateral (solo en vista móvil/tablet)
        const enlaces = sidebar.querySelectorAll('a');
        enlaces.forEach(function (enlace) {
            enlace.addEventListener('click', function () {
                if (window.innerWidth <= BREAKPOINT_PANEL) {
                    cerrarDrawer(false);
                }
            });
        });

        // Listener 4: Cerrar con la tecla Escape y regresar el foco al botón del menú
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && estaAbierto()) {
                cerrarDrawer(true);
            }
        });

        // Listener 5: Si la pantalla supera 1024px (ej. rotar tablet o ampliar ventana en PC),
        // se limpia el estado de drawer y el bloqueo de scroll para volver al sidebar fijo lateral
        window.addEventListener('resize', function () {
            if (window.innerWidth > BREAKPOINT_PANEL && (estaAbierto() || document.body.classList.contains('panel-drawer-open'))) {
                cerrarDrawer(false);
            }
        });
    }

    // Ejecutamos la inicialización apenas el DOM esté listo
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', inicializarPanelMovil);
    } else {
        inicializarPanelMovil();
    }
})();
