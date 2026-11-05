# Implementation Plan — Rediseño Visual Portal de Empleados

## Archivos a leer antes de cualquier cambio

1. `static/css/portal.css` — hoja de estilos completa (única)
2. `templates/dashboard.html` — sección welcome-badge y loop de módulos
3. `templates/login.html` — emblem + logo
4. `templates/users.html` — sección admin-link de formulario
5. `templates/permisos_employee.html` — sección admin-link de formulario

No modificar: `app.py`, `portal_db.py`, `templates/base.html`, ni ningún template de
`incapacidades_*`, `solicitudes_*`, `permisos_payroll.html`, `_queue_filters.html`,
`change_password.html`.

---

## FEAT-001 — Correcciones CSS (solo portal.css)

**Archivo único**: `static/css/portal.css`

### 1. Variables CSS en :root (ítem 10)
Añadir al bloque `:root` existente, después de `--shadow`:
```css
--radius: 14px;
--radius-sm: 9px;
--spacing: 24px;
```
Aplicar luego de forma consistente:
- `.module-card, .admin-link` → `border-radius: var(--radius);`
- `.module-icon` → `border-radius: 12px;` (dejar como está — es 12px, menor que --radius)
- `.login-card` → `border-radius: 20px;` (dejar como está)
- `.page-heading` → `border-radius: var(--radius);`

### 2. Font-weight inválidos (ítem 2)
Reemplazar TODAS las ocurrencias:
- `font-weight: 750` → `font-weight: 700`
- `font-weight: 650` → `font-weight: 600`
Ocurrencias confirmadas en portal.css: `.account-avatar`, `.account-password-link`,
`.module-link`, `.welcome-badge`, `.permission-facts strong`, `.status-badge`,
`.permission-review > summary`, `.permission-facts strong`.

### 3. Separación admin-link (ítem 3)
Cambiar `.admin-link { margin-top: 22px; ... }` → `margin-top: 24px`.
*(Actualmente es 22px; la instrucción pide 24px o más.)*

### 4. Tablas legibles — zebra striping y font-size (ítem 4)
Añadir después de `tbody tr:hover { ... }`:
```css
tbody tr:nth-child(even) { background: #f8fafc; }
td { font-size: 13px; }
```
*(La regla `td` general ya existe con `color: #415364`; añadir `font-size: 13px` en esa
misma regla o con selector específico después. El selector `td { font-size: 13px; }` se
añade al bloque de tabla existente; la regla que hay en `@media (max-width: 650px)` ya
reduce padding pero no font-size, así que no hay conflicto.)*

### 5. .page-heading margin-bottom (ítem 5)
Cambiar `.page-heading { ... margin-bottom: 24px; ... }` → `margin-bottom: 28px`.

### 6. Topbar responsive 650–900px (ítem 6)
Añadir una nueva media query entre el bloque de 900px y el de 650px:
```css
@media (max-width: 900px) and (min-width: 651px) {
    .topbar { padding: 0 18px; min-height: 68px; }
    .account-details { display: none; }
}
```
*(El bloque `@media (max-width: 900px)` existente solo controla grillas de formulario.
Este nuevo bloque gestiona el topbar en el rango intermedio sin afectar lo ya definido.)*

### 7. .welcome-badge-dot (ítem 8 — parte CSS)
Añadir al bloque `.welcome-badge > span` existente una clase más específica:
```css
.welcome-badge-dot { width: 7px; height: 7px; border-radius: 50%; background: #6fd19a; box-shadow: 0 0 0 4px #6fd19a24; flex: 0 0 auto; }
```
*(El selector `.welcome-badge > span` ya define el punto verde; mantenerlo para
retrocompatibilidad y añadir `.welcome-badge-dot` con los mismos valores para que el
template pueda usar la clase explícita.)*

### 8. .admin-link-form variante (ítem 9 — parte CSS)
Añadir después del bloque `.admin-link`:
```css
.admin-link-form { padding: 28px 30px; border-left: 3px solid var(--blue); }
```

### 9. Status badges — contraste (ítem 11)
Revisar los cuatro `.status-*` actuales:
- `status-pending`: `color: #855b0c` sobre `#fff8e9` → ratio ~4.6:1. Mejorar a `color: #7a5108` para llegar a AA.
- `status-payroll_pending`: `color: #285d91` sobre `#eef5fc` → ratio ~5.1:1. OK, dejar.
- `status-rejected`: `color: #9a3038` sobre `#fff1f1` → ratio ~4.8:1. Mejorar a `color: #8c2830`.
- `status-completed`: `color: #286544` sobre `#eff9f2` → ratio ~5.3:1. OK, dejar.

**Verificación FEAT-001**:
```powershell
# Iniciar el portal y abrir http://localhost:8510 en el navegador.
# Revisar visualmente: topbar entre 651–900px oculta account-details,
# tablas con filas alternas, módulos con íconos SVG, módulo admin separado 24px.
# No hay errores de consola del navegador.
cd "d:\juan\talento humano"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## FEAT-002 — Actualizaciones de Templates

### 10. Login — logo + emblem SVG (ítem 7)

**Archivo**: `templates/login.html`

Antes de `<div class="login-emblem" aria-hidden="true">TH</div>`, insertar:
```html
<img class="login-logo" src="{{url_for('static', filename='images/gotuplas-logo.png')}}" alt="GOTUPLAS" style="display:block;width:140px;margin:0 auto 20px;object-fit:contain;">
```

Reemplazar `<div class="login-emblem" aria-hidden="true">TH</div>` por el emblem con SVG de usuario/candado:
```html
<div class="login-emblem" aria-hidden="true">
  <svg xmlns="http://www.w3.org/2000/svg" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
    <circle cx="12" cy="8" r="4"/><path d="M4 20c0-4 3.6-7 8-7s8 3 8 7"/>
  </svg>
</div>
```

### 11. Dashboard — íconos SVG en módulos (ítem 1)

**Archivo**: `templates/dashboard.html`

Reemplazar:
```
<span class="module-icon" aria-hidden="true">{{ "%02d"|format(loop.index) }}</span>
```
por el bloque Jinja2 con 6 SVGs ciclando mediante `loop.index0 % 6`:
```html
<span class="module-icon" aria-hidden="true">
{%- set _icons = [
  '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>',
  '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>',
  '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 20c0-4 3.6-7 8-7s8 3 8 7"/></svg>',
  '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M12 2v2M12 20v2M4.22 4.22l1.42 1.42M18.36 18.36l1.42 1.42M2 12h2M20 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42"/></svg>',
  '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
  '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="9" y1="9" x2="15" y2="9"/><line x1="9" y1="12" x2="15" y2="12"/><line x1="9" y1="15" x2="13" y2="15"/></svg>'
] -%}
{{ _icons[loop.index0 % 6] | safe }}
</span>
```

### 12. Dashboard — welcome-badge (ítem 8 — parte template)

**Archivo**: `templates/dashboard.html`

Reemplazar:
```html
<span class="welcome-badge"><span aria-hidden="true"></span> Tu inicio</span>
```
por:
```html
<span class="welcome-badge"><span class="welcome-badge-dot" aria-hidden="true"></span>{{ role_title }}</span>
```
*(La variable `role_title` ya existe en el contexto del template, confirmado en el bloque eyebrow de la misma página: `{{ role_title }} · PORTAL DE TALENTO HUMANO`.)*

### 13. users.html — clase admin-link-form (ítem 9 — parte template)

**Archivo**: `templates/users.html`

Cambiar la primera `<section class="admin-link">` (la de "Crear usuario") a:
```html
<section class="admin-link admin-link-form">
```
La segunda sección (tabla de cuentas) se deja como `admin-link` sin modificar.

### 14. permisos_employee.html — clase admin-link-form (ítem 9 — parte template)

**Archivo**: `templates/permisos_employee.html`

Cambiar la primera `<section class="admin-link">` (la de "Datos del permiso") a:
```html
<section class="admin-link admin-link-form">
```
La segunda sección (tabla "Mis solicitudes") se deja como `admin-link`.

**Verificación FEAT-002**:
```powershell
cd "d:\juan\talento humano"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
# Además abrir el portal en el navegador y confirmar visualmente:
# - Página de login muestra logo + ícono SVG en el emblem
# - Dashboard muestra íconos SVG variados en los módulos
# - welcome-badge muestra rol dinámico (no "Tu inicio")
# - Formulario de crear usuario tiene borde izquierdo azul y más padding
# - Formulario de solicitar permiso tiene borde izquierdo azul y más padding
```

---

## Orden de ejecución y dependencias

```
FEAT-001 (solo portal.css)   →   FEAT-002 (templates que usan las clases nuevas)
```

FEAT-001 debe ir primero porque:
- FEAT-002 introduce `.welcome-badge-dot` y `.admin-link-form` en los templates; esas clases deben existir en el CSS antes de que el HTML renderice.

Ambas features dejan el portal en estado funcional al terminar.

---

## Restricciones confirmadas

- Sin cambios en `app.py`, `portal_db.py`, ni en ningún archivo Python.
- Sin renombrar clases en templates no listados arriba.
- Sin frameworks externos (sin Bootstrap, Tailwind, Alpine, etc.).
- Solo CSS vanilla + Jinja2.
- El archivo `static/images/gotuplas-logo.png` ya existe — no se necesita añadir ningún asset.
