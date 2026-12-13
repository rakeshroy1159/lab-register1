# Lab Register

A friendly desktop app for clinic and lab reception. Register each patient once, find them by mobile number, name or patient ID, and record visits, vital signs and prescriptions by department and doctor. Backups are encrypted with the login password.

## Features

- **First-run password**: the first person to open the app creates the login password.
- **Patient registration** with a duplicate check, so the same person is never entered twice.
- **Visits**: height, weight (BMI is calculated), blood pressure and pulse, plus complaint and diagnosis.
- **Prescriptions** added to each visit, with doctors grouped by department.
- **Patient history** shows every past visit.
- **Condition graphs**: each patient's current condition (Good, Watch or Concern), a blood pressure trend graph, and a clinic overview of who needs attention. These are screening guides only and do not replace a doctor's assessment.
- **Backup and restore**: encrypted `.lrbak` files, with an automatic backup each time the app closes.

## Run it from source

You need Python 3.11 or 3.12.

```
pip install -r requirements.txt
python lab_register.py
```

## Build the Windows app

Either double-click `build_exe.bat` on a Windows computer, or let GitHub build it for you:

1. Open the **Actions** tab of this repository.
2. Choose **Build Windows app**, then **Run workflow**.
3. When it finishes, download **Lab-Register-Windows** from the run page. It contains `Lab Register.exe`, which opens directly without a browser.

## Keep patient data private

- Keep this repository **private** on GitHub.
- Never commit patient records or backups. The `.gitignore` already blocks `*.db`, `*.lrbak` and the `Lab Register/` data folder.
- Store backups on a drive you control.

## Files

| File | Purpose |
| --- | --- |
| `lab_register.py` | The whole application |
| `requirements.txt` | Libraries the app needs |
| `build_exe.bat` | Builds the Windows `.exe` on your computer |
| `.github/workflows/build-windows.yml` | Builds the `.exe` on GitHub |
