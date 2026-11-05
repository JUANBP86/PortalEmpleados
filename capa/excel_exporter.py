import sqlite3
import xlsxwriter
import io
import os
import pandas as pd

DB_FILE = "capacitacion_gotuplas.db"

def generar_excel_oficial_bytes():
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {'in_memory': True})

    # Formatos de Celda
    fmt_titulo_corp = workbook.add_format({
        'bold': True, 'font_size': 14, 'font_name': 'Segoe UI',
        'font_color': '#FFFFFF', 'bg_color': '#1E3A8A', 'align': 'center', 'valign': 'vcenter'
    })
    fmt_subtitulo = workbook.add_format({
        'bold': True, 'font_size': 10, 'font_name': 'Segoe UI',
        'font_color': '#1E3A8A', 'bg_color': '#E0E7FF', 'align': 'left', 'valign': 'vcenter', 'border': 1
    })
    fmt_header = workbook.add_format({
        'bold': True, 'font_size': 9, 'font_name': 'Segoe UI',
        'font_color': '#FFFFFF', 'bg_color': '#1E40AF', 'align': 'center', 'valign': 'vcenter',
        'text_wrap': True, 'border': 1
    })
    fmt_header_sub = workbook.add_format({
        'bold': True, 'font_size': 8, 'font_name': 'Segoe UI',
        'font_color': '#1E293B', 'bg_color': '#F1F5F9', 'align': 'center', 'valign': 'vcenter', 'border': 1
    })
    fmt_data = workbook.add_format({
        'font_size': 8.5, 'font_name': 'Segoe UI', 'valign': 'vcenter', 'border': 1
    })
    fmt_data_center = workbook.add_format({
        'font_size': 8.5, 'font_name': 'Segoe UI', 'align': 'center', 'valign': 'vcenter', 'border': 1
    })
    fmt_data_num = workbook.add_format({
        'font_size': 8.5, 'font_name': 'Segoe UI', 'align': 'right', 'valign': 'vcenter', 'border': 1, 'num_format': '#,##0'
    })
    fmt_data_money = workbook.add_format({
        'font_size': 8.5, 'font_name': 'Segoe UI', 'align': 'right', 'valign': 'vcenter', 'border': 1, 'num_format': '$#,##0'
    })
    fmt_data_pct = workbook.add_format({
        'font_size': 8.5, 'font_name': 'Segoe UI', 'align': 'right', 'valign': 'vcenter', 'border': 1, 'num_format': '0.0%'
    })
    fmt_kpi_card = workbook.add_format({
        'bold': True, 'font_size': 18, 'font_name': 'Segoe UI',
        'font_color': '#1E3A8A', 'align': 'center', 'valign': 'vcenter', 'border': 2, 'bg_color': '#F8FAFC'
    })
    fmt_kpi_label = workbook.add_format({
        'bold': True, 'font_size': 9, 'font_name': 'Segoe UI',
        'font_color': '#64748B', 'align': 'center', 'valign': 'vcenter', 'bg_color': '#F8FAFC'
    })

    conn = sqlite3.connect(DB_FILE)

    # ==========================================
    # HOJA 1: DASHBOARD EJECUTIVO
    # ==========================================
    ws_dash = workbook.add_worksheet('DASHBOARD')
    ws_dash.hide_gridlines(False)
    ws_dash.merge_range('B2:K3', 'ABC GOTUPLAS S.A.S - TABLERO DE CONTROL HSEQ & FORMACIÓN 2026', fmt_titulo_corp)
    ws_dash.write('B4', 'Código: FO-TH-10 V.7 | Sistema Integrado de Gestión | Indicadores Oficiales', fmt_subtitulo)

    # KPIs en tarjetas
    df_ind = pd.read_sql("SELECT * FROM indicadores_mensuales ORDER BY orden ASC", conn)
    tot_prog = df_ind['prog_actividades'].sum()
    tot_ejec = df_ind['ejec_actividades'].sum()
    cump_pct = (tot_ejec / tot_prog) if tot_prog > 0 else 0
    meses_ejec = df_ind[df_ind['ejec_actividades'] > 0]
    cob_media = meses_ejec['cobertura_pct'].mean() if not meses_ejec.empty else 0
    efic_media = meses_ejec['eficacia_pct'].mean() if not meses_ejec.empty else 0

    cards = [
        ('B6:C6', 'B7:C8', 'CUMPLIMIENTO ANUAL', f"{cump_pct*100:.1f}%", 'Meta >= 90%'),
        ('D6:E6', 'D7:E8', 'COBERTURA PROMEDIO', f"{cob_media*100:.1f}%", 'Meta >= 90%'),
        ('F6:G6', 'F7:G8', 'EFICACIA PROMEDIO', f"{efic_media*100:.1f}%", 'Meta >= 90%'),
        ('H6:I6', 'H7:I8', 'ACTIVIDADES EJECUTADAS', f"{tot_ejec} / {tot_prog}", 'Anual'),
        ('J6:K6', 'J7:K8', 'COLABORADORES ACTIVOS', '216', 'Censo Gotuplas')
    ]
    for lbl_range, val_range, lbl, val, meta in cards:
        ws_dash.merge_range(lbl_range, f"{lbl} ({meta})", fmt_kpi_label)
        ws_dash.merge_range(val_range, val, fmt_kpi_card)

    # Tabla Resumen Mensual
    ws_dash.write('B10', 'CONSOLIDADO MENSUAL DE INDICADORES NORMATIVOS', fmt_subtitulo)
    headers_ind = ['Mes', 'Prog.', 'Ejec.', 'Cumplimiento', 'Cobertura', 'Eficacia', 'Meta', 'Estado / Alerta', 'Análisis Cualitativo']
    for c_i, h in enumerate(headers_ind):
        ws_dash.write(11, 1 + c_i, h, fmt_header)

    for r_i, row in df_ind.iterrows():
        r = 12 + r_i
        ws_dash.write(r, 1, row['mes'], fmt_data_center)
        ws_dash.write(r, 2, row['prog_actividades'], fmt_data_num)
        ws_dash.write(r, 3, row['ejec_actividades'], fmt_data_num)
        ws_dash.write(r, 4, row['cumplimiento_pct'], fmt_data_pct)
        ws_dash.write(r, 5, row['cobertura_pct'], fmt_data_pct)
        ws_dash.write(r, 6, row['eficacia_pct'], fmt_data_pct)
        ws_dash.write(r, 7, 0.90, fmt_data_pct)
        
        # Alerta
        if row['ejec_actividades'] == 0:
            estado_txt = "Pendiente"
        elif row['cumplimiento_pct'] >= 0.9:
            estado_txt = "Cumple"
        else:
            estado_txt = "Bajo Meta"
        ws_dash.write(r, 8, estado_txt, fmt_data_center)
        ws_dash.write(r, 9, row['analisis'] or '', fmt_data)

    ws_dash.set_column('A:A', 3)
    ws_dash.set_column('B:B', 8)
    ws_dash.set_column('C:D', 8)
    ws_dash.set_column('E:G', 14)
    ws_dash.set_column('H:I', 14)
    ws_dash.set_column('J:J', 50)

    # ==========================================
    # HOJA 2: PROGRAMA ANUAL (FO-TH-10)
    # ==========================================
    ws_prog = workbook.add_worksheet('PROGRAMA')
    ws_prog.merge_range('A1:AC2', 'PROGRAMA DE INDUCCIÓN, CAPACITACIÓN Y ENTRENAMIENTO 2026', fmt_titulo_corp)
    ws_prog.merge_range('A3:AC3', 'PO-TH-02 INDUCCIÓN, CAPACITACIÓN Y ENTRENAMIENTO | VERSIÓN 7 (OPTIMIZADA)', fmt_subtitulo)

    # Encabezados de tabla
    headers_prog_1 = ['TIPO', 'ACTIVIDADES', 'RESPONSABLES', 'ENTIDAD']
    for idx, h in enumerate(headers_prog_1):
        ws_prog.merge_range(4, idx, 5, idx, h, fmt_header)

    meses = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
    for m_i, m in enumerate(meses):
        c_p = 4 + m_i * 2
        c_e = 5 + m_i * 2
        ws_prog.merge_range(4, c_p, 4, c_e, m, fmt_header)
        ws_prog.write(5, c_p, 'P', fmt_header_sub)
        ws_prog.write(5, c_e, 'E', fmt_header_sub)
    ws_prog.merge_range(4, 28, 5, 28, 'OBSERVACIONES', fmt_header)

    df_caps = pd.read_sql("SELECT * FROM capacitaciones ORDER BY id ASC", conn)
    for r_i, row in df_caps.iterrows():
        r = 6 + r_i
        ws_prog.write(r, 0, row['tipo'], fmt_data_center)
        ws_prog.write(r, 1, row['actividad_nombre'], fmt_data)
        ws_prog.write(r, 2, row['responsable'], fmt_data)
        ws_prog.write(r, 3, row['entidad'], fmt_data)

        # Meses P y E
        m_keys = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
        for m_idx, m_k in enumerate(m_keys):
            p_val = row[f"{m_k}_p"]
            e_val = row[f"{m_k}_e"]
            ws_prog.write(r, 4 + m_idx*2, p_val if p_val else '', fmt_data_center)
            ws_prog.write(r, 5 + m_idx*2, e_val if e_val else '', fmt_data_center)
        ws_prog.write(r, 28, row['observaciones'] or '', fmt_data)

    # Fila de Totales
    r_tot = 6 + len(df_caps)
    ws_prog.write(r_tot, 0, 'TOTAL', fmt_header)
    ws_prog.write(r_tot, 1, '', fmt_header)
    ws_prog.write(r_tot, 2, '', fmt_header)
    ws_prog.write(r_tot, 3, '', fmt_header)
    for c in range(4, 28):
        col_letter = xlsxwriter.utility.xl_col_to_name(c)
        ws_prog.write_formula(r_tot, c, f"=SUM({col_letter}7:{col_letter}{r_tot})", fmt_header)
    ws_prog.write(r_tot, 28, '', fmt_header)

    ws_prog.set_column('A:A', 14)
    ws_prog.set_column('B:B', 42)
    ws_prog.set_column('C:C', 26)
    ws_prog.set_column('D:D', 20)
    for c in range(4, 28):
        ws_prog.set_column(c, c, 5)
    ws_prog.set_column('AC:AC', 25)

    # ==========================================
    # HOJA 3: ASISTENCIA Y CALIFICACIONES
    # ==========================================
    ws_asis = workbook.add_worksheet('ASISTENCIA')
    ws_asis.merge_range('A1:K2', 'CONTROL DE ASISTENCIA Y EVALUACIONES DE FORMACIÓN 2026', fmt_titulo_corp)
    
    # Encabezados base empleados
    emp_headers = ['N°', 'IDENTIFICACIÓN', 'NOMBRE COMPLETO', 'CARGO', 'TIPO', 'PROCESO', 'ÁREA', 'FECHA INGRESO', 'ESTADO']
    for idx, h in enumerate(emp_headers):
        ws_asis.merge_range(3, idx, 4, idx, h, fmt_header)

    df_emps = pd.read_sql("SELECT * FROM empleados ORDER BY id ASC", conn)
    for r_i, row in df_emps.iterrows():
        r = 5 + r_i
        ws_asis.write(r, 0, r_i + 1, fmt_data_center)
        ws_asis.write(r, 1, row['cedula'], fmt_data_center)
        ws_asis.write(r, 2, row['nombre'], fmt_data)
        ws_asis.write(r, 3, row['cargo'], fmt_data)
        ws_asis.write(r, 4, row['tipo'], fmt_data_center)
        ws_asis.write(r, 5, row['proceso'], fmt_data)
        ws_asis.write(r, 6, row['area'], fmt_data)
        ws_asis.write(r, 7, row['fecha_ingreso'] or '', fmt_data_center)
        ws_asis.write(r, 8, row['estado'], fmt_data_center)

    # Sesiones en columnas
    df_ses = pd.read_sql("SELECT * FROM sesiones_capacitacion ORDER BY id ASC", conn)
    col_start = 9
    for s_i, s_row in df_ses.iterrows():
        c_base = col_start + s_i * 4
        # Nombre de sesion arriba
        ws_asis.merge_range(2, c_base, 2, c_base + 3, s_row['mes'], fmt_header_sub)
        ws_asis.merge_range(3, c_base, 3, c_base + 3, s_row['nombre_sesion'][:30], fmt_header)
        ws_asis.write(4, c_base, 'FECHA', fmt_header_sub)
        ws_asis.write(4, c_base + 1, 'NOTA', fmt_header_sub)
        ws_asis.write(4, c_base + 2, '70-100', fmt_header_sub)
        ws_asis.write(4, c_base + 3, '0-69', fmt_header_sub)

    # Traer todos los registros de asistencia
    df_as_reg = pd.read_sql("SELECT * FROM asistencia_registro", conn)
    reg_lookup = {}
    for _, reg in df_as_reg.iterrows():
        reg_lookup[(reg['sesion_id'], reg['empleado_id'])] = reg

    for s_i, s_row in df_ses.iterrows():
        s_id = s_row['id']
        c_base = col_start + s_i * 4
        c_nota_letter = xlsxwriter.utility.xl_col_to_name(c_base + 1)

        for e_i, e_row in df_emps.iterrows():
            e_id = e_row['id']
            r = 5 + e_i
            reg = reg_lookup.get((s_id, e_id))
            if reg is not None:
                ws_asis.write(r, c_base, reg['fecha'] or '', fmt_data_center)
                ws_asis.write(r, c_base + 1, reg['nota'] or '', fmt_data_center)
            else:
                ws_asis.write(r, c_base, '', fmt_data_center)
                ws_asis.write(r, c_base + 1, '', fmt_data_center)

            row_num = r + 1
            # Fórmulas de Aprobado / Reprobado
            f_aprob = f'=IF(AND(ISNUMBER({c_nota_letter}{row_num}),{c_nota_letter}{row_num}>=70),"X","")'
            f_reprob = f'=IF(AND(ISNUMBER({c_nota_letter}{row_num}),{c_nota_letter}{row_num}<70),"X","")'
            ws_asis.write_formula(r, c_base + 2, f_aprob, fmt_data_center)
            ws_asis.write_formula(r, c_base + 3, f_reprob, fmt_data_center)

    ws_asis.set_column('A:A', 5)
    ws_asis.set_column('B:B', 12)
    ws_asis.set_column('C:C', 28)
    ws_asis.set_column('D:D', 22)
    ws_asis.set_column('E:G', 16)
    ws_asis.set_column('H:I', 12)

    # ==========================================
    # HOJA 4: DNC Y PRESUPUESTO
    # ==========================================
    ws_dnc = workbook.add_worksheet('DNC_PRESUPUESTO')
    ws_dnc.merge_range('A1:J2', 'DETECCIÓN DE NECESIDADES DE CAPACITACIÓN (DNC) Y CONTROL DE PRESUPUESTO 2026', fmt_titulo_corp)
    dnc_headers = ['Ítem', 'Tipo', 'Nombre de la Necesidad / Capacitación', 'Objetivo', 'Responsable', 'Duración (Hrs)', 'Entidad', 'Programados', 'Presupuestado', 'Ejecutado']
    for idx, h in enumerate(dnc_headers):
        ws_dnc.write(3, idx, h, fmt_header)

    df_dnc = pd.read_sql("SELECT * FROM necesidades_dnc ORDER BY item ASC", conn)
    for r_i, row in df_dnc.iterrows():
        r = 4 + r_i
        ws_dnc.write(r, 0, row['item'], fmt_data_center)
        ws_dnc.write(r, 1, row['tipo'], fmt_data_center)
        ws_dnc.write(r, 2, row['actividad_nombre'], fmt_data)
        ws_dnc.write(r, 3, row['objetivo'], fmt_data)
        ws_dnc.write(r, 4, row['responsable'], fmt_data)
        ws_dnc.write(r, 5, row['duracion_horas'], fmt_data_num)
        ws_dnc.write(r, 6, row['entidad'], fmt_data)
        ws_dnc.write(r, 7, row['personas_programadas'], fmt_data_num)
        ws_dnc.write(r, 8, row['presupuestado'], fmt_data_money)
        ws_dnc.write(r, 9, row['ejecutado'], fmt_data_money)

    ws_dnc.set_column('A:A', 6)
    ws_dnc.set_column('B:B', 12)
    ws_dnc.set_column('C:C', 38)
    ws_dnc.set_column('D:D', 32)
    ws_dnc.set_column('E:E', 22)
    ws_dnc.set_column('F:F', 12)
    ws_dnc.set_column('G:G', 20)
    ws_dnc.set_column('H:H', 12)
    ws_dnc.set_column('I:J', 16)

    # ==========================================
    # HOJA 5: DIRECTORIO DE COLABORADORES
    # ==========================================
    ws_col = workbook.add_worksheet('COLABORADORES')
    ws_col.merge_range('A1:H2', 'DIRECTORIO MAESTRO DE COLABORADORES - ABC GOTUPLAS S.A.S', fmt_titulo_corp)
    col_headers = ['N°', 'Cédula', 'Nombre Completo', 'Cargo', 'Tipo', 'Proceso', 'Área', 'Estado']
    for idx, h in enumerate(col_headers):
        ws_col.write(3, idx, h, fmt_header)

    for r_i, row in df_emps.iterrows():
        r = 4 + r_i
        ws_col.write(r, 0, r_i + 1, fmt_data_center)
        ws_col.write(r, 1, row['cedula'], fmt_data_center)
        ws_col.write(r, 2, row['nombre'], fmt_data)
        ws_col.write(r, 3, row['cargo'], fmt_data)
        ws_col.write(r, 4, row['tipo'], fmt_data_center)
        ws_col.write(r, 5, row['proceso'], fmt_data)
        ws_col.write(r, 6, row['area'], fmt_data)
        ws_col.write(r, 7, row['estado'], fmt_data_center)

    ws_col.set_column('A:A', 6)
    ws_col.set_column('B:B', 14)
    ws_col.set_column('C:C', 32)
    ws_col.set_column('D:D', 24)
    ws_col.set_column('E:G', 18)
    ws_col.set_column('H:H', 12)

    workbook.close()
    conn.close()
    output.seek(0)
    return output.getvalue()

def exportar_excel_archivo_disco(ruta_archivo="FO-TH-10 V.7 Programa de induccion capacitacion y entrenamiento 2026 (Optimizado).xlsx"):
    datos = generar_excel_oficial_bytes()
    with open(ruta_archivo, "wb") as f:
        f.write(datos)
    tam_kb = round(os.path.getsize(ruta_archivo) / 1024, 1)
    print(f"Archivo exportado con éxito a '{ruta_archivo}' ({tam_kb} KB).")
    return ruta_archivo, tam_kb

if __name__ == '__main__':
    exportar_excel_archivo_disco()
