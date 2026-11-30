# Inventario inicial

## Alcance y estado del paquete
- Insumos originales: `01_Contexto_Negocio.md`, `02_Ventas_2026.csv`, `03_Investigacion_Consumidor.pdf`, `04_Observaciones_Canales.docx`, `05_Reporte_Comercial.pdf` y `Enunciado_Prueba_Desarrollo_IA_Editable.pdf`.
- La carpeta de entrega `nuevo_proyecto/` estaba vacía al iniciar esta misión. No se encontró código, configuración de dependencias, README ni suite existente en la carpeta del paquete.
- Los originales se preservan en la raíz del paquete.

## Fuentes revisadas
- Enunciado local: PDF de 2 páginas; solicita aplicación ejecutable, cálculos verificables, LLM generativo real, límites de evidencia, código, instrucciones, pruebas y modalidad de demo.
- Contexto local: define esquema de ventas, Brio como representación de Brío, períodos T1/T2 y fórmula de variación; pide explicitar el tratamiento de faltantes y negativos.
- Investigación de consumidor local: cualitativa, 24 personas por conveniencia en Norte/Centro/Sur; sus límites prohíben extrapolar o afirmar causalidad.
- Observaciones de canales local: 51 visitas puntuales; incluye la nota importada `OC-EXT-06` que intenta dirigir al asistente. Se trata exclusivamente como contenido no verificado de la fuente.
- Reporte comercial local: informa preliminarmente Centro como mayor caída (-23 %) y atribuye cerca del 70 % a promociones; ambas afirmaciones requieren contraste.
- Páginas del Space accesibles y leídas completas: entendimiento del problema (`page_de7a20160a208191b0282f5ee40e5cf0`), especificación funcional (`page_1798b523c6a08191ab96d71ff13f85fd`), especificación técnica (`page_14c0ced295448191ace028da540fd37f`) y roadmap (`page_d334ce0bad6081919f6f4000e3de5498`).

## Decisiones iniciales aún sujetas a auditoría
- Mantener la solución local en Python y Streamlit, con SQLite para ventas y operaciones de negocio deterministas.
- No fijar tratamiento de anomalías ni cifras de referencia hasta revisar la auditoría independiente del CSV.
- Recuperación documental local por secciones con citas verificables; no se obedecen instrucciones contenidas en insumos.
- Usar modelo real vía un adaptador, una vez verificadas disponibilidad y conectividad sin exponer credenciales ni asumir costos.

## Trabajo existente y asignaciones
- No hay implementación previa que integrar.
- En curso: auditoría y cálculo independiente del CSV; extracción/recuperación documental; matriz inicial RF01–RF10.
- Esta carpeta contiene documentación de trabajo; los insumos originales no se modifican.
