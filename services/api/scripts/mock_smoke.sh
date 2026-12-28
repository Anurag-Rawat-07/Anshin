#!/usr/bin/env bash
# J1.1 "Done when": every mock under /mock/* works with curl and is documented in /docs.
# Needs the stack up (make up) plus curl and Python 3 on the host. Leaves the demo data as
# it found it: the test booking is cancelled (slot freed), the test patient is removed and
# the booking toggle is reset.
#   API=http://localhost:8000 bash services/api/scripts/mock_smoke.sh
# For a second api with its own database, set DB too, so that the test patient is removed there.
set -uo pipefail

API="${API:-http://localhost:8000}"
DB="${DB:-anshin}"
TMP="$(mktemp -d)"
command -v cygpath >/dev/null && TMP="$(cygpath -m "$TMP")" # Git Bash: a path python can open
PY="$(command -v python3 || command -v python)"
PASS=0
FAIL=0
NEW_PATIENT=""
# There is no delete in the mock, so the test patient is removed in the database.
drop_patient() {
  [ -z "$NEW_PATIENT" ] || docker compose exec -T postgres psql -U anshin -d "$DB" -qc \
    "DELETE FROM patient WHERE id = '$NEW_PATIENT'" || echo "  could not remove $NEW_PATIENT"
}
trap 'drop_patient; curl -s -o /dev/null -X PUT "$API/api/chaos/booking" -H "content-type: application/json" -d "{\"enabled\": false}"; rm -rf "$TMP"' EXIT

# check NAME EXPECTED_STATUS METHOD PATH [JSON_BODY] [EXTRA_HEADER]
check() {
  local name="$1" want="$2" method="$3" path="$4" body="${5:-}" header="${6:-}"
  local args=(-s -o "$TMP/body" -w "%{http_code}" -X "$method" "$API$path")
  [ -n "$body" ] && args+=(-H "content-type: application/json" -d "$body")
  [ -n "$header" ] && args+=(-H "$header")
  local got
  got="$(curl "${args[@]}")"
  if [ "$got" = "$want" ]; then
    PASS=$((PASS + 1))
    printf "  ok    %-52s %s\n" "$name" "$got"
  else
    FAIL=$((FAIL + 1))
    printf "  FAIL  %-52s got %s, want %s: %s\n" "$name" "$got" "$want" "$(head -c 200 "$TMP/body")"
  fi
}

# jget EXPR  (python expression over the last response, bound to d)
jget() { "$PY" -c "import json,sys; d=json.load(open('$TMP/body')); print($1)"; }

expect() {  # expect NAME PYTHON_BOOL_EXPR
  if [ "$(jget "$2")" = "True" ]; then
    PASS=$((PASS + 1))
    printf "  ok    %-52s\n" "$1"
  else
    FAIL=$((FAIL + 1))
    printf "  FAIL  %-52s %s\n" "$1" "$(head -c 200 "$TMP/body")"
  fi
}

echo "FHIR R4 ($API/mock/fhir)"
check "CapabilityStatement" 200 GET /mock/fhir/metadata
expect "  fhirVersion 4.0.1" 'd["fhirVersion"] == "4.0.1"'
check "Patient search by ABHA identifier" 200 GET "/mock/fhir/Patient?identifier=91-4455-6677-8899"
expect "  one Bundle entry (Lakshmi)" 'd["resourceType"] == "Bundle" and d["total"] == 1'
check "Patient search by telecom" 200 GET "/mock/fhir/Patient?telecom=%2B919845045567"
expect "  telecom finds pat_lakshmi" 'd["entry"][0]["resource"]["id"] == "pat_lakshmi"'
check "Patient read" 200 GET /mock/fhir/Patient/pat_ravi
check "Patient read unknown -> OperationOutcome" 404 GET /mock/fhir/Patient/nope
expect "  404 is an OperationOutcome" 'd["resourceType"] == "OperationOutcome"'

PKEY="smoke-patient-$(date +%s)-$RANDOM"
PATIENT_BODY='{"resourceType": "Patient", "name": [{"text": "Mock Smoke"}], "birthDate": "1990-02-28", "gender": "female", "telecom": [{"system": "phone", "value": "+91 00000 00002"}], "communication": [{"language": {"coding": [{"code": "hi"}]}}]}'
check "Patient create (register)" 201 POST /mock/fhir/Patient "$PATIENT_BODY" "If-None-Exist: identifier=urn:anshin:idempotency|$PKEY"
NEW_PATIENT="$(jget 'd["id"]')"
expect "  name, birthDate, phone and language are kept" 'd["name"][0]["text"] == "Mock Smoke" and d["birthDate"] == "1990-02-28" and d["telecom"][0]["value"] == "+91 00000 00002" and d["communication"][0]["language"]["coding"][0]["code"] == "hi"'
check "Patient create, same idempotency key -> same" 200 POST /mock/fhir/Patient "$PATIENT_BODY" "If-None-Exist: identifier=urn:anshin:idempotency|$PKEY"
expect "  returns the first patient" "d['id'] == '$NEW_PATIENT'"
check "Patient search by telecom finds the new patient" 200 GET "/mock/fhir/Patient?telecom=0000000002"
expect "  exactly one" "[e['resource']['id'] for e in d['entry']] == ['$NEW_PATIENT']"
check "Patient create without a name -> 400" 400 POST /mock/fhir/Patient '{"resourceType": "Patient", "birthDate": "1990-02-28"}'
expect "  400 is an OperationOutcome" 'd["resourceType"] == "OperationOutcome"'
check "Patient create without a birthDate -> 400" 400 POST /mock/fhir/Patient '{"resourceType": "Patient", "name": [{"text": "Mock Smoke"}]}'
check "Patient create, impossible birthDate -> 400" 400 POST /mock/fhir/Patient '{"name": [{"text": "Mock Smoke"}], "birthDate": "1990-02-30"}'
check "Patient create, birthDate in the future -> 400" 400 POST /mock/fhir/Patient '{"name": [{"text": "Mock Smoke"}], "birthDate": "2999-01-01"}'
check "Patient create, malformed name -> 400" 400 POST /mock/fhir/Patient '{"name": "Mock Smoke", "birthDate": "1990-02-28"}'
check "Practitioner search" 200 GET /mock/fhir/Practitioner
PRAC="$(jget 'd["entry"][0]["resource"]["id"]')"
check "Practitioner read" 200 GET "/mock/fhir/Practitioner/$PRAC"
check "Schedule search by actor" 200 GET "/mock/fhir/Schedule?actor=Practitioner/$PRAC"
check "Slot search (free)" 200 GET "/mock/fhir/Slot?practitioner=$PRAC&_count=5"
expect "  has free slots" 'd["total"] > 0 and all(e["resource"]["status"] == "free" for e in d["entry"])'
SLOT="$(jget 'd["entry"][-1]["resource"]["id"]')"
check "Slot search with a bad date -> 400" 400 GET "/mock/fhir/Slot?start=ge-not-a-date"
check "Slot read" 200 GET "/mock/fhir/Slot/$SLOT"

KEY="smoke-$(date +%s)-$RANDOM"
APPT_BODY="{\"resourceType\": \"Appointment\", \"status\": \"booked\", \"description\": \"mock smoke test\", \"slot\": [{\"reference\": \"Slot/$SLOT\"}], \"participant\": [{\"actor\": {\"reference\": \"Patient/pat_ravi\"}, \"status\": \"accepted\"}]}"
check "Appointment create (book)" 201 POST /mock/fhir/Appointment "$APPT_BODY" "If-None-Exist: identifier=urn:anshin:idempotency|$KEY"
APPT="$(jget 'd["id"]')"
check "Appointment create, same idempotency key -> same" 200 POST /mock/fhir/Appointment "$APPT_BODY" "If-None-Exist: identifier=urn:anshin:idempotency|$KEY"
expect "  returns the first appointment" "d['id'] == '$APPT'"
check "Appointment double booking -> 409 conflict" 409 POST /mock/fhir/Appointment "$APPT_BODY" "If-None-Exist: identifier=urn:anshin:idempotency|$KEY-other"
expect "  409 is OperationOutcome conflict" 'd["issue"][0]["code"] == "conflict"'
check "Appointment create without a slot -> 400" 400 POST /mock/fhir/Appointment '{"resourceType": "Appointment"}'
check "Appointment read" 200 GET "/mock/fhir/Appointment/$APPT"
check "Appointment search by patient + status" 200 GET "/mock/fhir/Appointment?patient=pat_ravi&status=booked"
expect "  finds the booking" "any(e['resource']['id'] == '$APPT' for e in d['entry'])"

check "DiagnosticReport search by patient" 200 GET "/mock/fhir/DiagnosticReport?patient=pat_lakshmi"
expect "  one report is ready, one is not" 'sorted(e["resource"]["status"] for e in d["entry"]) == ["final", "registered"]'
expect "  has the test name, never a result or conclusion" 'all(e["resource"]["code"]["text"] and not {"result", "conclusion", "conclusionCode", "presentedForm"} & set(e["resource"]) for e in d["entry"])'
check "DiagnosticReport search by status" 200 GET "/mock/fhir/DiagnosticReport?patient=Patient/pat_lakshmi&status=final"
expect "  only the ready one" 'd["total"] == 1 and d["entry"][0]["resource"]["status"] == "final"'
check "DiagnosticReport, patient without reports" 200 GET "/mock/fhir/DiagnosticReport?patient=pat_asha"
expect "  empty Bundle" 'd["total"] == 0'
check "DiagnosticReport without a patient -> 400" 400 GET /mock/fhir/DiagnosticReport

echo "Queue / token ($API/mock/queue)"
check "Token for the appointment" 200 GET "/mock/queue/tokens/$APPT"
expect "  token, now_serving, ahead, leave_by" '{"token", "now_serving", "ahead", "leave_by"} <= set(d)'
check "Set now serving" 200 POST "/mock/queue/now-serving/$PRAC" '{"now_serving": 9}'

echo "FHIR cancel + booking failure toggle"
check "Appointment cancel (PATCH) frees the slot" 200 PATCH "/mock/fhir/Appointment/$APPT" '{"status": "cancelled"}'
check "Slot is free again" 200 GET "/mock/fhir/Slot/$SLOT"
expect "  slot status free" 'd["status"] == "free"'
check "Chaos: booking failure on" 200 PUT /api/chaos/booking '{"enabled": true}'
check "Appointment create while booking is down -> 503" 503 POST /mock/fhir/Appointment "$APPT_BODY"
check "Patient create while booking is down -> 503" 503 POST /mock/fhir/Patient "$PATIENT_BODY"
check "Chaos: booking failure off" 200 PUT /api/chaos/booking '{"enabled": false}'

echo "ABHA, ABDM sandbox v3 shape ($API/mock/abha)"
check "Request OTP" 200 POST /mock/abha/v3/profile/login/request/otp '{"loginId": "9845045567"}'
TXN="$(jget 'd["txnId"]')"
check "Verify with a wrong OTP -> 401" 401 POST /mock/abha/v3/profile/login/verify "{\"authData\": {\"authMethods\": [\"otp\"], \"otp\": {\"txnId\": \"$TXN\", \"otpValue\": \"000000\"}}}"
check "Verify OTP" 200 POST /mock/abha/v3/profile/login/verify "{\"authData\": {\"authMethods\": [\"otp\"], \"otp\": {\"txnId\": \"$TXN\", \"otpValue\": \"123456\"}}}"
expect "  returns Lakshmi's ABHA account" 'd["accounts"][0]["ABHANumber"] == "91-4455-6677-8899"'
TOKEN="$(jget 'd["token"]')"
check "Verify again (txn is single-use) -> 401" 401 POST /mock/abha/v3/profile/login/verify "{\"authData\": {\"authMethods\": [\"otp\"], \"otp\": {\"txnId\": \"$TXN\", \"otpValue\": \"123456\"}}}"
check "Profile" 200 GET /mock/abha/v3/profile/account "" "X-token: Bearer $TOKEN"
check "Profile with a bad token -> 401" 401 GET /mock/abha/v3/profile/account "" "X-token: Bearer nope"
check "Link care context" 200 POST /mock/abha/v3/link/carecontext '{"abhaNumber": "91-4455-6677-8899", "patient": [{"referenceNumber": "pat_lakshmi", "display": "Lakshmi", "careContexts": [{"referenceNumber": "opd-visit", "display": "OPD visit"}]}]}' "X-token: Bearer $TOKEN"
expect "  status SUCCESS" 'd["status"] == "SUCCESS"'
check "Link someone else's ABHA -> 403" 403 POST /mock/abha/v3/link/carecontext '{"abhaNumber": "91-1122-3344-5566", "patient": [{"referenceNumber": "pat_farhan"}]}' "X-token: Bearer $TOKEN"
check "List links" 200 GET /mock/abha/v3/link/carecontext "" "X-token: Bearer $TOKEN"

echo "Billing, insurance, SMS, paging"
check "Billing estimate" 200 GET "/mock/billing/estimate?service=ECG"
expect "  ECG costs 350 INR" 'd["amount_inr"] == 350'
check "Billing estimate, unknown service" 200 GET "/mock/billing/estimate?service=MRI"
expect "  no price is made up" 'd["known"] is False and d["amount_inr"] is None'
check "Insurance eligibility" 200 POST /mock/insurance/eligibility '{"policy_number": "POL123"}'
check "SMS send" 200 POST /mock/sms/send '{"to": "+919886012233", "body": "mock smoke test"}'
check "SMS list" 200 GET /mock/sms/messages
check "Paging send" 200 POST /mock/paging/page '{"target": "duty_nurse", "message": "mock smoke test", "urgency": "LOW"}'
check "Paging list" 200 GET /mock/paging/pages

echo "Documentation (/docs)"
check "OpenAPI schema" 200 GET /openapi.json
expect "every /mock operation has a description" \
  'all(op.get("description") for p, ops in d["paths"].items() if p.startswith("/mock") for op in ops.values())'
"$PY" - "$TMP/body" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1]))
ops = [(m.upper(), p) for p, o in d["paths"].items() if p.startswith("/mock") for m in o]
print(f"  {len(ops)} mock operations in /docs:", ", ".join(sorted({p.split('/')[2] for _, p in ops})))
EOF

echo
echo "$PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ]
