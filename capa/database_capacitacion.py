import sqlite3

DB_FILE = "capacitacion_gotuplas.db"

def init_db():
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS capacitaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tipo TEXT,
            nombre TEXT,
            objetivo TEXT,
            responsable TEXT,
            fuente TEXT,
            modalidad TEXT,
            duracion_horas INTEGER,
            entidad TEXT,
            refrigerio TEXT,
            presupuestado REAL,
            ejecutado REAL
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS asistencia (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            capacitacion_id INTEGER,
            cedula TEXT,
            nombre_empleado TEXT,
            cargo TEXT,
            area TEXT,
            estado TEXT,
            FOREIGN KEY(capacitacion_id) REFERENCES capacitaciones(id)
        )
    ''')
    conn.commit()
    conn.close()

def guardar_capacitacion(tipo, nombre, objetivo, responsable, fuente, modalidad, duracion, entidad, refrigerio, presupuestado):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO capacitaciones (tipo, nombre, objetivo, responsable, fuente, modalidad, duracion_horas, entidad, refrigerio, presupuestado, ejecutado)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.0)
    ''', (tipo, nombre, objetivo, responsable, fuente, modalidad, duracion, entidad, refrigerio, presupuestado))
    conn.commit()
    conn.close()

def registrar_asistencia_db(cap_id, cedula, nombre_empleado, cargo, area, estado):
    conn = sqlite3.connect(DB_FILE)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO asistencia (capacitacion_id, cedula, nombre_empleado, cargo, area, estado)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (cap_id, cedula, nombre_empleado, cargo, area, estado))
    conn.commit()
    conn.close()