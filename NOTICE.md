# Third-party content

VaxReach's own code is released under the MIT License (`LICENSE`). The project also contains
or uses the following material, which keeps its own terms.

## Data

| Material | Where | Source | Terms |
| --- | --- | --- | --- |
| National 2009 H1N1 Flu Survey (NHFS) | `data/raw/`, `data/processed/`, the trained model in `ml/artifacts/` | U.S. Department of Health and Human Services (DHHS), National Center for Health Statistics (NCHS), and the Centers for Disease Control and Prevention (CDC) | U.S. Government work in the public domain. NCHS asks users to cite the source and not to attempt to identify any respondent. |
| Curated version of the NHFS files | `data/raw/*.csv` | DrivenData, *Flu Shot Learning: Predict H1N1 and Seasonal Flu Vaccines*, files from the tutorial repository <https://github.com/drivendataorg/tutorial-flu-shot-learning> | The repository is published under the MIT License. Details and citations: `data/README.md`. |
| Sample residents | `backend/app/data/sample_profiles.json` | Rows of the unlabelled NHFS test file (anonymous respondents, not real people on file) | As the NHFS above. |

## Knowledge-base documents

Copies of the source documents are in `kb/sources/`; extracted passages and their embeddings
are in `kb/build/`. Every document's title, publisher, URL, retrieval date, SHA-256 and licence
are listed in `kb/manifest.json`.

| Publisher | Documents | Terms |
| --- | --- | --- |
| Centers for Disease Control and Prevention (CDC), including ACIP recommendations in *MMWR*, Vaccine Information Statements and two pages on how adults can find and pay for vaccines | 27 | U.S. Government works in the public domain. |
| Community Preventive Services Task Force (*The Community Guide*) | 9 | U.S. Government works in the public domain. |
| Centers for Medicare & Medicaid Services (Medicare.gov) | 1 | U.S. Government work in the public domain. |
| WHO Regional Office for Europe, *TIP: Tailoring Immunization Programmes* (2019) | 1 | Creative Commons Attribution-NonCommercial-ShareAlike 3.0 IGO (CC BY-NC-SA 3.0 IGO), as stated in the document. The passages in `kb/build/` are an adaptation (extracted and split text of chapters on barriers and interventions). WHO does not endorse this project. Non-commercial use only; adaptations are shared under the same licence. |

Citations shown by the application name the publisher and link to the original page.

## Font

| Material | Where | Source | Terms |
| --- | --- | --- | --- |
| Noto Sans SC Regular, version 2.004 | `backend/app/agent/fonts/NotoSansSC-Regular.otf` | Noto CJK fonts, <https://github.com/notofonts/noto-cjk> (`Sans/SubsetOTF/SC/`) | SIL Open Font License 1.1, copy in `backend/app/agent/fonts/OFL.txt`. Used unmodified to set PDF briefs written in Chinese; the PDFs embed only the glyphs they use. |

## Software dependencies

Python and JavaScript libraries are installed from their registries at the versions pinned in
`uv.lock` and `frontend/package-lock.json`; each keeps its own licence. They are not copied into
this repository.

## Model providers

The application calls hosted model APIs (DeepSeek, Alibaba Cloud Model Studio, and optionally
OpenAI or Google Gemini) with keys the operator supplies. Their terms of service apply to that
use; no provider content is redistributed here.
