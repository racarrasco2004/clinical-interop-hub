"""Tests de la página de inicio y de los endpoints de la guía de prueba."""


def test_home_and_static_assets(client):
    r = client.get("/")
    assert r.status_code == 200 and "Pruébalo tú mismo" in r.text
    assert client.get("/static/fonts.css").status_code == 200
    assert client.get("/static/fonts/inter-latin-wght-normal.woff2").status_code == 200
    assert client.get("/static/nada.css").status_code == 404


def test_status_starts_empty(client):
    s = client.get("/hub/status").json()
    assert s["total"] == 0 and s["demo"] == 0 and s["dicom_files"] == 0
    assert s["counts"]["Patient"] == 0


def test_sample_hl7_list(client):
    samples = client.get("/hub/sample-hl7").json()["samples"]
    assert {s["key"] for s in samples} == {"adt_a01", "oru_r01"}
    assert all(s["text"].startswith("MSH|") for s in samples)


def test_hl7_convert_saves_and_reuses_patient(client):
    samples = {s["key"]: s["text"] for s in client.get("/hub/sample-hl7").json()["samples"]}
    a = client.post("/hl7/convert", content=samples["adt_a01"])
    assert a.status_code == 200
    assert a.json()["counts"]["Patient"] == 1 and a.json()["patientId"]
    b = client.post("/hl7/convert", content=samples["oru_r01"]).json()
    assert b["counts"]["Observation"] == 3
    assert b["patientId"] == a.json()["patientId"]              # mismo paciente, sin duplicar
    assert client.get("/hub/status").json()["counts"]["Patient"] == 1


def test_hl7_convert_errors(client):
    r = client.post("/hl7/convert", content="esto no es HL7")
    assert r.status_code == 400 and r.json()["resourceType"] == "OperationOutcome"
    assert client.post("/hl7/convert", content="").status_code == 400


def test_dicom_and_hl7_share_the_patient(client):
    """El paciente del mensaje HL7 es el mismo de las imágenes de ejemplo."""
    client.post("/dicom/samples")
    samples = {s["key"]: s["text"] for s in client.get("/hub/sample-hl7").json()["samples"]}
    client.post("/hl7/convert", content=samples["oru_r01"])
    names = [p["name"][0]["family"] for p in client.get("/Patient?_count=50").json()["entry"] and
             [e["resource"] for e in client.get("/Patient?_count=50").json()["entry"]]]
    assert names.count("Pérez") == 1


def test_reset_clears_everything(client):
    client.post("/dicom/samples")
    client.post("/dashboard/seed?patients=50")
    assert client.get("/hub/status").json()["total"] > 0
    r = client.delete("/hub/reset").json()
    assert r["removed"] > 0 and r["files"] == 20
    s = client.get("/hub/status").json()
    assert s["total"] == 0 and s["dicom_files"] == 0
