# Guía de prueba: cómo probar el hub y explicarlo fácil

Tiempo: unos 10 minutos. Al final sabrás probar cada parte y qué decir de ella.

## 0. Antes de empezar

1. Abre la carpeta del proyecto en VS Code (la que contiene `requirements.txt`).
2. En la terminal, con el entorno activo (`(.venv)` al inicio):
   ```powershell
   uvicorn app.main:app --reload
   ```
3. Abre http://127.0.0.1:8000. Debe aparecer la página de inicio.
4. ¿Quieres partir de cero? Pulsa **Reiniciar todo** en la página de inicio.

## 1. Recorrido de prueba

| Paso | Qué haces | Qué deberías ver | Qué decir (simple) |
|---|---|---|---|
| **1** | En Inicio, paso 1: **Cargar imágenes** | "Listo: 20 imágenes nuevas". Los contadores suben: Pacientes y Estudios de imagen | "Cargo imágenes médicas. El hub lee cada archivo y crea la ficha del paciente y del examen." |
| **2** | Paso 2: **Convertir y guardar** (elige "Ingreso" y luego "Resultados de laboratorio") | A la izquierda el mensaje HL7; a la derecha el paciente en FHIR. Pacientes **no sube** la segunda vez | "Este mensaje es el idioma antiguo de los hospitales. Lo traduzco a FHIR. Como el paciente ya existe, lo reconoce y no lo duplica." |
| **3** | Paso 3: **Abrir el visor**. Elige la serie "TC de tórax" (la de 16 imágenes) | La imagen de TC y, a la derecha, la pestaña FHIR con "1 Patient · 2 ImagingStudy · 1 Encounter…" | "La imagen y el mensaje de laboratorio quedaron conectados al mismo paciente." |
| **3b** | En el visor: rueda del mouse, botón **Pulmón**, **Regla**, **Invertir** | Los cortes cambian; el pulmón se ve más claro; la regla da mm | "El contraste (ventana) cambia qué tejido se ve: pulmón, hueso, partes blandas." |
| **3c** | Pestaña **Etiquetas DICOM** y filtra "Patient" | Lista de datos del archivo | "El archivo DICOM trae pegados los datos del paciente. De ahí los saco." |
| **4** | Paso 4: **Generar datos de demostración** y abre el **Dashboard** | KPI, gráficos, mapa de calor, tabla de alertas | "Con datos de un hospital inventado calculo espera en urgencias, ocupación y reingresos, en vivo." |
| **4b** | En el dashboard: cambia 7/30/90 días, camas, pasa el mouse, **Ver tabla** | Todo se recalcula; aparecen tooltips y tablas | "Cada gráfico tiene su tabla para leer los números exactos." |
| **5** | Abre http://127.0.0.1:8000/docs → `GET /Patient` → *Try it out* | JSON de pacientes | "Toda la información está disponible por API, para que otros sistemas la usen." |
| **6** | En Inicio, pega en el cuadro HL7 un texto cualquiera ("hola") y convierte | Mensaje de error claro | "Valida: no guarda algo mal formado." |
| **6b** | En Inicio, sección **Receptor HL7 en vivo**: elige un mensaje y pulsa **Enviar por la red**. Luego, en otra terminal: `python -m app.mllp send samples/hl7/oru_r01.hl7` | ACK con `MSA|AA` y una fila nueva en la tabla | "Así llegan los mensajes en un hospital real: por un puerto, con respuesta de recibido (ACK)." |
| **7** | En la terminal: `python -m pytest -q` | `82 passed` | "Tiene pruebas automáticas: si rompo algo, avisan." |

## 2. Cómo explicarlo en 30 segundos

> "En un hospital, cada sistema habla un idioma: el laboratorio manda mensajes HL7, las imágenes son DICOM. Mi proyecto los traduce a un idioma común, FHIR, los conecta al mismo paciente y los muestra en un visor de imágenes y un dashboard de indicadores. Es un proyecto educativo con datos ficticios."

## 3. Cómo explicarlo en 3 minutos (para una entrevista)

1. **El problema:** sistemas que no se entienden entre sí.
2. **La solución:** un hub que recibe HL7 y DICOM y guarda todo como fichas FHIR.
3. **Un detalle técnico:** para no duplicar pacientes compara el identificador (ID + emisor). Por eso el HL7 y el DICOM del mismo paciente se unen.
4. **Otro detalle:** los mensajes se guardan "todo o nada" (transacción), así nunca queda un paciente a medias.
5. **El resultado visible:** visor de imágenes y dashboard que se calcula en vivo.
6. **Calidad:** 82 pruebas, y recibe mensajes HL7 por la red (MLLP) como un sistema real automáticas y todo con datos ficticios.

## 4. Mini glosario

- **Interoperabilidad:** que sistemas distintos intercambien datos y los entiendan igual.
- **HL7 v2:** mensajes de texto entre sistemas hospitalarios (ingresos, resultados).
- **FHIR:** estándar moderno; los datos son fichas en JSON enlazadas (Patient, Encounter, Observation…).
- **DICOM:** formato de imágenes médicas; incluye datos del paciente dentro del archivo.
- **Estudio / serie / corte:** un examen completo / un grupo de imágenes del examen / una imagen (una "rebanada").
- **Ventana (Window/Level):** qué rango de grises se muestra; cambia el contraste de la imagen.
- **Mediana:** el valor del medio; no la distorsionan unos pocos casos extremos (por eso se usa en la espera).
- **P90:** el valor bajo el cual está el 90 % de los casos.

## 5. Preguntas que te pueden hacer

- **¿Por qué FHIR y no solo HL7 v2?** FHIR usa JSON y REST, es más fácil de integrar y es lo que se está adoptando.
- **¿Cómo evitas duplicar pacientes?** Por identificador (sistema + valor).
- **¿Por qué una transacción?** Para que, si algo falla, no se guarde nada a medias.
- **¿De dónde salen las imágenes?** Unas las generé yo (ficticias); otras son archivos de prueba públicos y anonimizados de pydicom.
- **¿Qué mejorarías?** Autenticación, PostgreSQL, más tipos de mensaje HL7 y terminologías estándar (LOINC, SNOMED).

## 6. Si algo no funciona

| Problema | Solución |
|---|---|
| La página no abre | Revisa que `uvicorn` siga corriendo en la terminal |
| `No such file requirements.txt` | Estás en la carpeta exterior; entra a la que contiene `requirements.txt` |
| Contadores en 0 tras cargar | Recarga la página (F5) |
| Quiero empezar de cero | **Reiniciar todo** en Inicio |
