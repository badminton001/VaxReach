# Structured dataset

## Source

The data comes from the **National 2009 H1N1 Flu Survey (NHFS)**, a telephone survey run by the
U.S. Centers for Disease Control and Prevention (CDC) between late 2009 and mid-2010. It asked
respondents whether they had received the H1N1 and seasonal flu vaccines, together with questions
about their opinions, protective behaviours, health status and demographics.

- **Original source**: CDC, National Center for Immunization and Respiratory Diseases (NCIRD) and
  National Center for Health Statistics (NCHS). *National 2009 H1N1 Flu Survey* public-use data
  file. <https://www.cdc.gov/nchs/nis/data_files_h1n1.htm>
- **Curated version used here**: DrivenData, *Flu Shot Learning: Predict H1N1 and Seasonal Flu
  Vaccines* (practice competition). <https://www.drivendata.org/competitions/66/flu-shot-learning/>
  The three CSV files come from DrivenData's official tutorial
  repository, <https://github.com/drivendataorg/tutorial-flu-shot-learning>.

## Files in `raw/`

| File | Rows | Columns | SHA-256 (first 16 hex) | Use |
| --- | --- | --- | --- | --- |
| `training_set_features.csv` | 26,707 | 36 (`respondent_id` + 35 features) | `9a805f24b45fd9bd` | Features for analysis and modelling |
| `training_set_labels.csv` | 26,707 | 3 (`respondent_id`, `h1n1_vaccine`, `seasonal_vaccine`) | `0ad33a821b96666a` | Targets |
| `test_set_features.csv` | 26,708 | 36 | `fbb8e4f208c222a1` | No labels. Not used for training or evaluation; a source of example "new resident" profiles for the application |

`respondent_id` is aligned row by row between the feature and label files.

## Targets

| Target | Positive rate | Role |
| --- | --- | --- |
| `seasonal_vaccine` | 46.6% | **Primary target** |
| `h1n1_vaccine` | 21.2% | Not modelled. It is a label, so it is never used as a feature when predicting `seasonal_vaccine` |

## Known characteristics

Most features are ordinal or categorical. Missing values are concentrated in a few columns
(measured on the training features): `employment_occupation` 50.4%, `employment_industry` 49.9%,
`health_insurance` 46.0%, `income_poverty` 16.6%, `doctor_recc_seasonal` 8.1%. Three columns
(`hhs_geo_region`, `employment_industry`, `employment_occupation`) are anonymised as random
strings by the data provider.

The files contain no survey weights, so every rate computed from them (for example "46.6 %
vaccinated") is a rate in this sample, not an estimate for the U.S. population; adults aged 65+
are 25.6 % of the respondents, more than their share of U.S. adults. The survey covers the
2009-10 season, a pandemic season with unusual public attention to flu vaccination, which is a
further reason why relationships found here may not carry over to other years. Opinions, the
doctor's recommendation and vaccination status were recorded in the same interview after the
season, so part of their association may be a result of vaccination rather than a cause
(`ml/artifacts/MODEL_CARD.md`, limitations).

## Licence and citation

The NHFS public-use file is a work of the U.S. Government and is in the public domain. NCHS asks
users to cite the source and not to attempt to identify respondents. DrivenData provides the
data "courtesy of the United States National Center for Health Statistics" and gives the NCHS
citation below as the one to use.

Please cite both:

> U.S. Department of Health and Human Services (DHHS). National Center for Health Statistics.
> *The National 2009 H1N1 Flu Survey*. Hyattsville, MD: Centers for Disease Control and
> Prevention, 2012.

> DrivenData. (2020). *Flu Shot Learning: Predict H1N1 and Seasonal Flu Vaccines*. Retrieved
> 16 November 2026 from https://www.drivendata.org/competitions/66/flu-shot-learning/



**Redistribution.** The three CSV files are committed to this repository so that the notebook
and the training script run without a download. They were taken from DrivenData's public,
MIT-licensed tutorial repository (`drivendataorg/tutorial-flu-shot-learning`, folder `data/`),
which publishes the same files; the survey itself is public domain. DrivenData's competition
rules ask registered participants not to redistribute the competition data; this project did not
enter the competition.

## `processed/`

The train/test split used by all modelling and evaluation. Produced by `uv run python -m ml.data`
(deterministic; re-running it reproduces the files byte for byte).

| File | Rows | Content |
| --- | --- | --- |
| `train.csv` | 21,365 | `respondent_id`, 35 features, both labels |
| `test.csv` | 5,342 | same columns; held out until the final model evaluation |
| `split_info.json` | — | method, seed, sizes, positive rates and SHA-256 of both files |

- Method: stratified 80/20 hold-out on `seasonal_vaccine`, `random_state=42`, done before any
  fitting. Positive rate is 46.56 % in both parts.
- Values are the raw survey answers, unmodified. Imputation, encoding and feature engineering are
  **not** baked into these files; they live in the scikit-learn pipeline
  (`ml.features.build_preprocessor`), which is fitted on `train.csv` only and saved with the model.
- `h1n1_vaccine` is kept as a column but is never used as a feature.
