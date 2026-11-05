import streamlit as st
from database_capacitacion import init_db
from views_capacitacion import (
    render_asistencia_view,
    render_indicadores_view,
    render_programa_view,
)

init_db()

st.set_page_config(
    page_title="GOTUPLAS - Programa de Capacitación",
    page_icon="📚",
    layout="wide",
)

st.title("📚 GOTUPLAS - Programa de Inducción, Capacitación y Entrenamiento")
st.write(
    "Sistema modular avanzado idéntico al formato corporativo FO-TH-10 V.6."
)

menu = [
    "Cronograma y Programa Anual",
    "Control de Asistencia",
    "Indicadores y Control de Cambios",
]
choice = st.sidebar.selectbox("Menú de Navegación", menu)

if choice == "Cronograma y Programa Anual":
  render_programa_view()
elif choice == "Control de Asistencia":
  render_asistencia_view()
elif choice == "Indicadores y Control de Cambios":
  render_indicadores_view()