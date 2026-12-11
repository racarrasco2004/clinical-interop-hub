# Cómo funciona Clinical Interop Hub (explicado simple)

## La idea en una frase

Un hospital tiene sistemas que **no hablan el mismo idioma**: unos mandan mensajes HL7 v2, otros guardan imágenes DICOM, otros necesitan datos en FHIR. Este proyecto los **traduce y los junta en un solo lugar**, y encima los muestra en un visor y un dashboard.

```
 Mensaje HL7 v2 ──► [converter.py] ──► recursos FHIR ──┐
                                                        ├──► SQLite ──► API FHIR (main.py)
 Archivo DICOM ───► [dicom_service.py] ► Patient +  ────┘                │
                                         ImagingStudy                    ├──► Visor (viewer.html)
                                                                         └──► Dashboard (dashboard.py + dashboard.html)
```

## Los 3 estándares

| Estándar | Qué es | Analogía |
|---|---|---|
| **HL7 v2** | Mensajes de texto entre sistemas del hospital (ingresos, resultados de laboratorio). Campos separados por `\|`. | Un telegrama |
| **FHIR** | Datos clínicos como JSON, con recursos (Patient, Encounter, Observation…) que se conectan por referencias. | Fichas ordenadas, con enlaces entre ellas |
| **DICOM** | Imágenes médicas + datos del paciente y del equipo dentro del mismo archivo. | Una foto con una etiqueta pegada atrás |

## Cada archivo, qué hace

| Archivo | Rol |
|---|---|
| `app/main.py` | El servidor (FastAPI). Recibe peticiones, valida, guarda en SQLite y responde. |
| `app/converter.py` | Lee un mensaje HL7 v2 y lo convierte en recursos FHIR. |
| `app/dicom_service.py` | Lee archivos DICOM, saca los datos y prepara la imagen para mostrarla. |
| `app/dashboard.py` | Calcula los indicadores (espera, ocupación, reingresos…). |
| `app/seed_demo.py` | Inventa un hospital ficticio para poder ver el dashboard. |
| `app/static/*.html` | Las pantallas (JavaScript puro, sin librerías). |
| `tests/` | Pruebas automáticas: si rompes algo, avisan. |
| `app/static/home.html` | Página de inicio: guía de 4 pasos con botones para probar todo. |
| `app/static/fonts/` | Tipografías incluidas, para que se vea igual sin internet. |
| `GUIA_DE_PRUEBA.md` | Cómo probar el hub y qué decir en cada paso. |

## 1. La base de datos: una sola tabla

Todo FHIR se guarda en **una tabla** con 4 columnas: `id`, `resource_type`, `body` (el JSON completo) y `last_updated`.
Es simple a propósito: FHIR ya es JSON, así que no hace falta una tabla por cada tipo.

## 2. Guardar un recurso (`store_resource` en main.py)

```python
error = validate(resource_type, body)          # 1) ¿está bien armado?
if error:
    raise FhirError(400, "invalid", error)
check_references(conn, resource_type, body)    # 2) ¿existen las cosas a las que apunta?
new_id = new_id or str(uuid.uuid4())           # 3) id único
body["id"] = new_id
stamp_meta(body, 1)                            # 4) versión y fecha
conn.execute("INSERT INTO resources ...")      # 5) guardar
```

Lo importante: **nunca se guarda algo inválido** y **no puede existir un Encounter que apunte a un Patient inexistente**. Los errores se devuelven como `OperationOutcome`, el formato de error de FHIR.

## 3. Transacciones: todo o nada (`process_transaction`)

Un mensaje HL7 trae paciente + atención + resultados juntos. Se envían como un *Bundle*. Si algo falla, **no se guarda nada** (así nunca queda un paciente a medias).

Dos trucos que vale la pena entender:

- **`urn:uuid` → referencias reales.** Dentro del Bundle los recursos se refieren entre sí con ids temporales. `replace_references` recorre el JSON y los cambia por `Patient/abc123` una vez creados.
- **Orden de creación.** `items.sort(key=CREATE_ORDER)` guarda primero Patient y luego lo que depende de él, aunque el Bundle venga en otro orden.

## 4. No duplicar pacientes (`find_patient_by_identifier`)

Si llega un segundo mensaje del mismo paciente (mismo `system` + `value` de identificador, por ejemplo el RUT), se **reutiliza** el Patient existente. Esto es lo que hace que **el DICOM y el HL7 queden asociados a la misma persona**: ambos generan el identificador con el mismo formato (`urn:hl7v2:authority:{emisor}`).

## 5. El conversor HL7 → FHIR (`converter.py`)

Un mensaje HL7 son líneas llamadas *segmentos*:

```
PID|1||12345678^^^HOSPITAL_DEMO||Pérez^Ana^María||19850312|F
```

El conversor hace tres cosas:
1. **Separa** por `|` (campos), `^` (componentes) y `~` (repeticiones) → `parse_message`.
2. **Mapea** cada segmento a un recurso: `PID`→Patient, `PV1`→Encounter, `OBX`→Observation, `DG1`→Condition.
3. **Arma el Bundle** → `hl7v2_to_fhir`.

Detalles útiles: `hl7_datetime` convierte fechas `20260310143000` a ISO con zona horaria; `to_number` decide si un resultado es número (valueQuantity) o texto.

## 6. DICOM (`dicom_service.py`)

- **`pydicom`** lee el archivo. Los datos del paciente salen de etiquetas (PatientName, PatientID, StudyInstanceUID…).
- Con eso se crea el **Patient** y el **ImagingStudy** en FHIR. El ImagingStudy guarda *referencias* (UIDs), **no los píxeles**: estos quedan en `dicom_files/`.
- **Mostrar la imagen:** los píxeles de una TC están en unidades Hounsfield. `apply_modality_lut` los convierte y se envían al navegador como enteros de 16 bits.
- **Brillo/contraste en el visor = Window/Level.** El navegador toma un rango de valores (ancho `W` y centro `L`) y lo estira a grises 0–255. Por eso el preset "pulmón" y el de "hueso" muestran cosas distintas de la misma imagen.

## 7. Dashboard (`dashboard.py`)

No guarda nada: **calcula en vivo** recorriendo los recursos FHIR. Ejemplos de cómo sale cada indicador:

- **Espera en urgencias:** en cada Encounter, minutos entre el estado `arrived` y `in-progress` de `statusHistory`. Se muestra la **mediana** (el valor del medio; los casos extremos no la distorsionan) y el **P90** (el 90 % espera menos que eso).
- **Ocupación:** cuántos pacientes hospitalizados hay a las 12:00 de cada día ÷ camas totales.
- **Reingreso a 30 días:** de las altas del período, qué porcentaje volvió a hospitalizarse dentro de 30 días.
- **Comparación con el período anterior:** solo si hay datos de ese período (si no, no inventa).

`seed_demo.py` usa una semilla fija (`random.Random(2026)`), por eso genera **siempre los mismos datos**. Los datos falsos llevan una etiqueta (`meta.tag`) para poder borrarlos sin tocar los reales.

## 8. Cómo habla el navegador con el servidor

Las pantallas hacen `fetch("/dashboard/data?days=30")` y reciben JSON; luego JavaScript dibuja con SVG. El servidor no genera HTML dinámico: **API por un lado, pantalla por otro**. Es el mismo patrón de cualquier aplicación web moderna.

## 9. Receptor de red MLLP (`mllp.py`)

HL7 v2 en la vida real viaja por TCP, no por HTTP. MLLP es solo un "sobre": el mensaje va entre `0x0B` (inicio) y `0x1C 0x0D` (fin). El receptor:

1. Escucha en el puerto 2575 (`asyncio`, atiende varias conexiones a la vez).
2. `FrameReader` junta los pedazos que llegan (la red puede partir o pegar mensajes) y entrega mensajes completos.
3. Llama a la misma función que usa la API web (`ingest_hl7`): así hay una sola lógica de conversión.
4. Responde un ACK: `AA` aceptado, `AR` inválido (no reenviar), `AE` error interno (reintentar).

La base de datos es bloqueante, por eso se llama con `asyncio.to_thread`: así no frena a los demás clientes.

## 10. Para contarlo en una entrevista

> "Construí un hub de interoperabilidad que recibe mensajes HL7 v2 y los convierte a FHIR R4, ingiere imágenes DICOM y las vincula al mismo paciente por identificador, expone todo en una API REST con validación e integridad referencial, y un dashboard de indicadores clínicos. recibe HL7 por red (MLLP) con ACK, todo con datos ficticios y 82 pruebas automáticas."

Preguntas que te pueden hacer:
- **¿Por qué FHIR y no solo HL7 v2?** FHIR usa JSON y REST, es más fácil de integrar y es lo que se está adoptando.
- **¿Cómo evitas duplicar pacientes?** Por identificador (system + value).
- **¿Por qué una transacción?** Para que no queden datos a medias.
- **¿Por qué mediana y no promedio en la espera?** Porque pocos casos muy largos distorsionan el promedio.
- **¿Qué mejorarías?** Autenticación, PostgreSQL, más tipos de mensaje HL7 y terminología estandarizada (LOINC/SNOMED).
