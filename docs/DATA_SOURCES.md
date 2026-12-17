# DiabCare AI — Data Sources & Licensing

> **Policy:** No dataset images are ever committed to Git. Record exact access dates, sizes, and class distributions after downloading datasets locally or on Colab/Kaggle.

---

## 1. APTOS 2019 Blindness Detection (Training & Internal Validation/Test)
- **Provider:** Aravind Eye Hospital (India) & Asia Pacific Tele-Ophthalmology Society (APTOS)
- **Source URL:** `https://www.kaggle.com/c/aptos2019-blindness-detection`
- **Licence / Terms:** Kaggle Competition Rules & Competition Open-Source/Academic Benchmark Terms (requires accepting rules on Kaggle; intended for academic/non-commercial research unless explicitly permitted otherwise).
- **Intended Role in DiabCare AI:** Stratified training, validation, and held-out internal test splits (after perceptual-hash deduplication).
- **Labels:** 5 ICDR severity grades (`0` No DR, `1` Mild, `2` Moderate, `3` Severe, `4` Proliferative DR).
- **Local Access Date / Size / Class Distribution:** *Pending local download — populate automatically by running `python scripts/prepare_data.py`.*

### How to Download (Manual / Kaggle API)
1. Sign in to Kaggle and accept the competition rules at `https://www.kaggle.com/c/aptos2019-blindness-detection/rules`.
2. Download `train.csv` and `train_images/` via Kaggle CLI (`kaggle competitions download -c aptos2019-blindness-detection`) or browser.
3. Extract into `data/raw/aptos2019/` (git-ignored).

---

## 2. IDRiD — Indian Diabetic Retinopathy Image Dataset (External Validation Only)
- **Provider:** Shri Guru Gobind Singhji Institute of Engineering and Technology (Nanded, India) / IEEE DataPort
- **Source URL:** `https://ieee-dataport.org/open-access/indian-diabetic-retinopathy-image-dataset-idrid`
- **Licence / Terms:** Creative Commons Attribution (**CC-BY**) via IEEE DataPort (free IEEE account required to download; attribution and DOI citation required).
- **Intended Role in DiabCare AI:** **External validation only** (Disease Grading subset — `B. Disease Grading`) with zero retraining/fine-tuning on IDRiD images.
- **Labels:** 5 DR grades (`0`–`4`) matching the ICDR scale.
- **Local Access Date / Size / Class Distribution:** *Pending local download — populate automatically by running `python scripts/prepare_data.py --idrid-dir data/raw/idrid`.*

### How to Download (Manual)
1. Register/sign in at IEEE DataPort and visit the IDRiD dataset page above.
2. Download the **Disease Grading** archive (`B. Disease Grading.zip`).
3. Extract into `data/raw/idrid/` (git-ignored).

---

## 3. Clinical Follow-Up Guidelines (Draft Reference Text)
- **Source:** International Council of Ophthalmology (ICO), *ICO Guidelines for Diabetic Eye Care* (2017).
- **Status:** Draft wording embedded in `ml/retinal/config.yaml` and flagged **UNVERIFIED — needs clinician review** before any clinical presentation.
- **Known Scope Limit:** Fundus photography alone does not assess Diabetic Macular Edema (DME) thickness/OCT; referral timelines assume DR grade only.
