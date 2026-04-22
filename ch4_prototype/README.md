# Secure Medication Communication Prototype

This is a small academic demonstration prototype built for an MSc dissertation chapter on the design and evaluation of a secure web-based medication communication system using RBAC.

## Demo accounts
- prescriber1 / Password123!
- pharmacist1 / Password123!
- nurse1 / Password123!
- admin1 / Password123!

## Run locally
```bash
python app.py
```
Then open `http://127.0.0.1:5001`.

## Purpose
The system demonstrates:
- role-based authentication and route protection
- case-level medication communication threads
- role-bound actions such as proposing, approving, and acknowledging medication changes
- audit logging for accountability and traceability
- synthetic data only for simulation-based evaluation
