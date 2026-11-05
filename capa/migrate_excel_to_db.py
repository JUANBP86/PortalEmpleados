import sqlite3
import openpyxl
import os

EXCEL_FILE = "FO-TH-10 V.6 Programa de inducción capacitación y entrenamiento 2026.xlsx"
DB_FILE = "capacitacion_gotuplas.db"

def migrate():
    print(f"Iniciando migración desde '{EXCEL_FILE}'...")
    if not os.path.exists(EXCEL_FILE):
        print(f"Error: {EXCEL_FILE} no existe.")
        return

    wb = openpyxl.load_workbook(EXCEL_FILE, data_only=True)
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()

    # Recrear tablas con esquema completo
    cur.execute("DROP TABLE IF EXISTS asistencia_registro;")
    cur.execute("DROP TABLE IF EXISTS sesiones_capacitacion;")
    cur.execute("DROP TABLE IF EXISTS empleados;")
    cur.execute("DROP TABLE IF EXISTS capacitaciones;")
    cur.execute("DROP TABLE IF EXISTS necesidades_dnc;")
    cur.execute("DROP TABLE IF EXISTS indicadores_mensuales;")
    cur.execute("DROP TABLE IF EXISTS control_cambios;")

    # 1. Tabla Empleados
    cur.execute("""
        CREATE TABLE empleados (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cedula TEXT UNIQUE,
            nombre TEXT,
            cargo TEXT,
            tipo TEXT,
            proceso TEXT,
            area TEXT,
            fecha_ingreso_inicial TEXT,
            fecha_ingreso TEXT,
            fecha_retiro TEXT,
            estado TEXT DEFAULT 'Activo'
        );
    """)

    # 2. Tabla Capacitaciones (Programa Anual)
    cur.execute("""
        CREATE TABLE capacitaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT,
            actividad_nombre TEXT,
            objetivo TEXT,
            responsable TEXT,
            entidad TEXT,
            ene_p INTEGER DEFAULT 0, ene_e INTEGER DEFAULT 0,
            feb_p INTEGER DEFAULT 0, feb_e INTEGER DEFAULT 0,
            mar_p INTEGER DEFAULT 0, mar_e INTEGER DEFAULT 0,
            abr_p INTEGER DEFAULT 0, abr_e INTEGER DEFAULT 0,
            may_p INTEGER DEFAULT 0, may_e INTEGER DEFAULT 0,
            jun_p INTEGER DEFAULT 0, jun_e INTEGER DEFAULT 0,
            jul_p INTEGER DEFAULT 0, jul_e INTEGER DEFAULT 0,
            ago_p INTEGER DEFAULT 0, ago_e INTEGER DEFAULT 0,
            sep_p INTEGER DEFAULT 0, sep_e INTEGER DEFAULT 0,
            oct_p INTEGER DEFAULT 0, oct_e INTEGER DEFAULT 0,
            nov_p INTEGER DEFAULT 0, nov_e INTEGER DEFAULT 0,
            dic_p INTEGER DEFAULT 0, dic_e INTEGER DEFAULT 0,
            observaciones TEXT
        );
    """)

    # 3. Tabla Necesidades DNC y Presupuesto
    cur.execute("""
        CREATE TABLE necesidades_dnc (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            item INTEGER,
            tipo TEXT,
            actividad_nombre TEXT,
            objetivo TEXT,
            responsable TEXT,
            fuente TEXT,
            presencial TEXT,
            virtual TEXT,
            interna TEXT,
            externa TEXT,
            duracion_horas REAL,
            entidad TEXT,
            aplica_refrigerio TEXT,
            personas_programadas INTEGER,
            presupuestado REAL,
            ejecutado REAL
        );
    """)

    # 4. Sesiones y Registro Detallado de Asistencia y Calificaciones
    cur.execute("""
        CREATE TABLE sesiones_capacitacion (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capacitacion_id INTEGER,
            mes TEXT,
            nombre_sesion TEXT,
            col_index INTEGER,
            FOREIGN KEY (capacitacion_id) REFERENCES capacitaciones(id)
        );
    """)

    cur.execute("""
        CREATE TABLE asistencia_registro (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sesion_id INTEGER,
            capacitacion_id INTEGER,
            empleado_id INTEGER,
            cedula TEXT,
            fecha TEXT,
            nota TEXT,
            nota_num REAL,
            aprobado INTEGER, -- 1 si >= 70, 0 si < 70, NULL si NA/NP
            estado TEXT, -- 'Aprobó', 'Reprobó', 'NP', 'NA', 'Asistió'
            FOREIGN KEY (sesion_id) REFERENCES sesiones_capacitacion(id),
            FOREIGN KEY (capacitacion_id) REFERENCES capacitaciones(id),
            FOREIGN KEY (empleado_id) REFERENCES empleados(id)
        );
    """)

    # 5. Indicadores Mensuales y Análisis
    cur.execute("""
        CREATE TABLE indicadores_mensuales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            mes TEXT UNIQUE,
            orden INTEGER,
            prog_actividades INTEGER DEFAULT 0,
            ejec_actividades INTEGER DEFAULT 0,
            cumplimiento_pct REAL DEFAULT 0.0,
            pers_programadas INTEGER DEFAULT 0,
            pers_capacitadas INTEGER DEFAULT 0,
            cobertura_pct REAL DEFAULT 0.0,
            eval_aprobadas INTEGER DEFAULT 0,
            eval_totales INTEGER DEFAULT 0,
            eficacia_pct REAL DEFAULT 0.0,
            analisis TEXT
        );
    """)

    # 6. Control de Cambios
    cur.execute("""
        CREATE TABLE control_cambios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT,
            descripcion TEXT,
            elaboro TEXT,
            reviso TEXT,
            aprobo TEXT
        );
    """)

    # A. Cargar Empleados desde ASISTENCIA
    ws_asis = wb['ASISTENCIA']
    empleados_map = {} # cedula -> emp_id
    emp_count = 0
    for r in range(11, 227):
        ced = ws_asis.cell(r, 2).value
        nom = ws_asis.cell(r, 3).value
        car = ws_asis.cell(r, 4).value
        tip = ws_asis.cell(r, 5).value
        pro = ws_asis.cell(r, 6).value
        are = ws_asis.cell(r, 7).value
        fi_ini = str(ws_asis.cell(r, 8).value or '')[:10]
        fi = str(ws_asis.cell(r, 9).value or '')[:10]
        fr = str(ws_asis.cell(r, 10).value or '')[:10]
        est = str(ws_asis.cell(r, 11).value or 'Activo').strip()
        if est.lower() in ['activos', 'activo']:
            est = 'Activo'
        elif est.lower() in ['inactivos', 'inactivo']:
            est = 'Inactivo'

        if ced and nom:
            ced_clean = str(ced).strip()
            cur.execute("""
                INSERT OR REPLACE INTO empleados (cedula, nombre, cargo, tipo, proceso, area, fecha_ingreso_inicial, fecha_ingreso, fecha_retiro, estado)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (ced_clean, str(nom).strip(), str(car or '').strip(), str(tip or '').strip(), str(pro or '').strip(), str(are or '').strip(), fi_ini, fi, fr, est))
            emp_id = cur.lastrowid
            empleados_map[ced_clean] = emp_id
            emp_count += 1
    print(f"-> Migrados {emp_count} empleados.")

    # B. Cargar Programa Anual desde PROGRAMA
    ws_prog = wb['PROGRAMA']
    actividades_map = {} # nom_lower -> id
    m_cols = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
    act_count = 0
    for r in range(17, 70):
        tipo = ws_prog.cell(r, 1).value
        act = ws_prog.cell(r, 2).value
        resp = ws_prog.cell(r, 3).value
        ent = ws_prog.cell(r, 4).value
        if act:
            act_clean = str(act).strip()
            # extraer meses P y E
            p_e_vals = []
            for idx in range(12):
                p = ws_prog.cell(r, 5 + idx*2).value or 0
                e = ws_prog.cell(r, 6 + idx*2).value or 0
                p_int = int(p) if isinstance(p, (int, float)) else 1 if p else 0
                e_int = int(e) if isinstance(e, (int, float)) else 1 if e else 0
                p_e_vals.extend([p_int, e_int])
            obs = str(ws_prog.cell(r, 29).value or '').strip()

            cur.execute("""
                INSERT INTO capacitaciones (
                    tipo, actividad_nombre, objetivo, responsable, entidad,
                    ene_p, ene_e, feb_p, feb_e, mar_p, mar_e, abr_p, abr_e,
                    may_p, may_e, jun_p, jun_e, jul_p, jul_e, ago_p, ago_e,
                    sep_p, sep_e, oct_p, oct_e, nov_p, nov_e, dic_p, dic_e,
                    observaciones
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (str(tipo or 'General').strip(), act_clean, '', str(resp or '').strip(), str(ent or '').strip(), *p_e_vals, obs))
            cap_id = cur.lastrowid
            actividades_map[act_clean.lower()] = cap_id
            act_count += 1
    print(f"-> Migradas {act_count} actividades del Programa Anual.")

    # C. Cargar Necesidades DNC
    ws_nec = wb['NECESIDADES']
    nec_count = 0
    for r in range(10, 111):
        item = ws_nec.cell(r, 1).value
        tipo = ws_nec.cell(r, 2).value
        nom = ws_nec.cell(r, 3).value
        obj = ws_nec.cell(r, 4).value
        resp = ws_nec.cell(r, 5).value
        fuente = ws_nec.cell(r, 6).value
        pres = str(ws_nec.cell(r, 7).value or '')
        virt = str(ws_nec.cell(r, 8).value or '')
        inter = str(ws_nec.cell(r, 9).value or '')
        exter = str(ws_nec.cell(r, 10).value or '')
        dur = ws_nec.cell(r, 11).value or 0
        ent = ws_nec.cell(r, 12).value
        refr = str(ws_nec.cell(r, 13).value or '')
        prog = ws_nec.cell(r, 14).value or 0
        presup = ws_nec.cell(r, 82).value or 0
        ejec = ws_nec.cell(r, 83).value or 0
        if nom:
            cur.execute("""
                INSERT INTO necesidades_dnc (
                    item, tipo, actividad_nombre, objetivo, responsable, fuente,
                    presencial, virtual, interna, externa, duracion_horas, entidad,
                    aplica_refrigerio, personas_programadas, presupuestado, ejecutado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (item, tipo, str(nom).strip(), str(obj or '').strip(), str(resp or '').strip(), str(fuente or '').strip(),
                  pres, virt, inter, exter, float(dur) if isinstance(dur, (int, float)) else 0.0,
                  str(ent or '').strip(), refr, int(prog) if isinstance(prog, (int, float)) else 0,
                  float(presup) if isinstance(presup, (int, float)) else 0.0,
                  float(ejec) if isinstance(ejec, (int, float)) else 0.0))
            nec_count += 1
    print(f"-> Migradas {nec_count} necesidades / DNC presupuestales.")

    # D. Cargar Sesiones y Registro de Asistencia
    current_mes = "ENERO"
    sesiones = []
    for c in range(12, 440):
        mes_val = ws_asis.cell(8, c).value
        if mes_val and str(mes_val).strip() not in ['', '|']:
            current_mes = str(mes_val).strip()

        act_val = ws_asis.cell(9, c).value
        if act_val and str(act_val).strip() not in ['', 'None']:
            act_nom = str(act_val).strip()
            # buscar ID capacitacion
            matched_cap_id = None
            for name_k, cid in actividades_map.items():
                if name_k in act_nom.lower() or act_nom.lower() in name_k:
                    matched_cap_id = cid
                    break

            cur.execute("""
                INSERT INTO sesiones_capacitacion (capacitacion_id, mes, nombre_sesion, col_index)
                VALUES (?, ?, ?, ?)
            """, (matched_cap_id, current_mes, act_nom, c))
            ses_id = cur.lastrowid
            sesiones.append((ses_id, matched_cap_id, c))

    print(f"-> Creadas {len(sesiones)} sesiones de capacitación en ASISTENCIA.")

    # Insertar registros de asistencia y notas
    asis_rows = 0
    for ses_id, cap_id, c in sesiones:
        col_fecha = c
        col_nota = c + 1
        for r in range(11, 227):
            ced = ws_asis.cell(r, 2).value
            if not ced:
                continue
            ced_clean = str(ced).strip()
            emp_id = empleados_map.get(ced_clean)
            if not emp_id:
                continue

            f_val = ws_asis.cell(r, col_fecha).value
            n_val = ws_asis.cell(r, col_nota).value
            if f_val is None and n_val is None:
                continue

            f_str = str(f_val)[:10] if f_val else ''
            n_str = str(n_val).strip() if n_val is not None else ''

            nota_num = None
            aprobado = None
            estado = 'Asistió'

            if n_str.upper() == 'NP':
                estado = 'NP'
            elif n_str.upper() == 'NA':
                estado = 'NA'
            else:
                try:
                    val_float = float(n_str)
                    nota_num = val_float
                    if val_float >= 70:
                        aprobado = 1
                        estado = 'Aprobó'
                    else:
                        aprobado = 0
                        estado = 'Reprobó'
                except ValueError:
                    pass

            cur.execute("""
                INSERT INTO asistencia_registro (
                    sesion_id, capacitacion_id, empleado_id, cedula, fecha, nota, nota_num, aprobado, estado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (ses_id, cap_id, emp_id, ced_clean, f_str, n_str, nota_num, aprobado, estado))
            asis_rows += 1

    print(f"-> Migrados {asis_rows} registros individuales de asistencia y notas.")

    # E. Cargar Control de Cambios
    for r in range(134, 137):
        f = ws_prog.cell(r, 1).value
        d = ws_prog.cell(r, 2).value
        e = ws_prog.cell(r, 3).value
        if f or d:
            cur.execute("""
                INSERT INTO control_cambios (fecha, descripcion, elaboro, reviso, aprobo)
                VALUES (?, ?, ?, ?, ?)
            """, (str(f or ''), str(d or ''), str(e or ''), 'Líder SIG', 'Dirección General'))
    print("-> Migrado Control de Cambios.")

    # F. Cargar Indicadores Mensuales del Excel
    meses_info = [
        ('Ene', 1), ('Feb', 2), ('Mar', 3), ('Abr', 4), ('May', 5), ('Jun', 6),
        ('Jul', 7), ('Ago', 8), ('Sep', 9), ('Oct', 10), ('Nov', 11), ('Dic', 12)
    ]
    for idx, (m_txt, m_ord) in enumerate(meses_info):
        col_idx = 2 + idx # En PROGRAMA fila 75, col 2=Ene, 3=Feb, etc.
        p_act = ws_prog.cell(75, col_idx).value or 0
        e_act = ws_prog.cell(76, col_idx).value or 0
        cump = ws_prog.cell(77, col_idx).value or 0.0
        cob = ws_prog.cell(96, col_idx).value or 0.0
        efic = ws_prog.cell(115, col_idx).value or 0.0
        analisis = ws_prog.cell(81 + idx, 2).value or ''

        cur.execute("""
            INSERT OR REPLACE INTO indicadores_mensuales (
                mes, orden, prog_actividades, ejec_actividades, cumplimiento_pct,
                pers_programadas, pers_capacitadas, cobertura_pct,
                eval_aprobadas, eval_totales, eficacia_pct, analisis
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (m_txt, m_ord, int(p_act) if isinstance(p_act, (int, float)) else 0,
              int(e_act) if isinstance(e_act, (int, float)) else 0,
              float(cump) if isinstance(cump, (int, float)) else 0.0,
              0, 0, float(cob) if isinstance(cob, (int, float)) else 0.0,
              0, 0, float(efic) if isinstance(efic, (int, float)) else 0.0,
              str(analisis)))

    conn.commit()
    conn.close()
    print(" Migración completada exitosamente en capacitacion_gotuplas.db.")

if __name__ == '__main__':
    migrate()
