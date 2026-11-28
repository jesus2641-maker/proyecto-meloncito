-- ==============================================================================
-- Migración 08: Persistencia de intentos fallidos de login en base de datos
-- ==============================================================================
-- ADVERTENCIA: Realiza un respaldo completo de la base de datos antes de ejecutar
-- esta migración. No fija un nombre de base de datos (no usa `USE ...`).
-- ==============================================================================

CREATE TABLE IF NOT EXISTS login_intentos (
    id_intento INT AUTO_INCREMENT PRIMARY KEY,
    ip VARCHAR(45) NOT NULL,
    email VARCHAR(150) NOT NULL,
    intentos INT NOT NULL DEFAULT 1,
    ultimo_intento DATETIME NOT NULL,
    bloqueado_hasta DATETIME NULL,
    UNIQUE KEY uq_login_ip_email (ip, email)
);
