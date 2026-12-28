# Figures and Diagrams

All images used by the notebook, the report and the README. The charts in `figures/` are produced by
[the notebook](../notebooks/vaccination_analysis_and_modeling.ipynb).

## System diagrams (`diagrams/`)

| File | Shows |
| --- | --- |
| [system_architecture.png](diagrams/system_architecture.png) | Browser, front end, backend, agent, model, RAG pipeline, database and hosted APIs |
| [prediction_rag_agent_loop.png](diagrams/prediction_rag_agent_loop.png) | How one prediction drives retrieval and the agent, with sample resident P-003 |
| [request_sequence.png](diagrams/request_sequence.png) | One outreach request, from the browser to the saved plan |
| [offline_build_pipeline.png](diagrams/offline_build_pipeline.png) | How the model and the knowledge base are built before deployment |

[workbench.png](workbench.png) is a screenshot of the running application.

## Notebook charts (`figures/`)

| Notebook section | Files |
| --- | --- |
| 1. Dataset overview | [target_distribution](figures/target_distribution.png) |
| 2. Data quality | [missing_overview](figures/missing_overview.png), [missing_cooccurrence](figures/missing_cooccurrence.png) |
| 3. Feature engineering | [engineered_features](figures/engineered_features.png) |
| 4. Visual analysis | [opinions_vs_vaccination](figures/opinions_vs_vaccination.png), [doctor_recommendation](figures/doctor_recommendation.png), [demographics_vs_vaccination](figures/demographics_vs_vaccination.png), [risk_x_effectiveness](figures/risk_x_effectiveness.png) |
| 5.1 Correlation | [spearman_with_target](figures/spearman_with_target.png), [spearman_matrix](figures/spearman_matrix.png), [cramers_v](figures/cramers_v.png) |
| 5.2 Clustering | [cluster_selection](figures/cluster_selection.png), [personas_profile](figures/personas_profile.png), [clustering_benchmark](figures/clustering_benchmark.png) |
| 5.3 Association rules | [rule_lift_single](figures/rule_lift_single.png) |
| 9. Model comparison | [model_comparison](figures/model_comparison.png) |
| 10. Hyper-parameter tuning | [hyperparameter_tuning](figures/hyperparameter_tuning.png) |
| 11. Calibration and threshold | [calibration_curve](figures/calibration_curve.png), [threshold_tradeoff](figures/threshold_tradeoff.png) |
| 12. Hold-out evaluation | [final_evaluation_grid](figures/final_evaluation_grid.png) |
| 13. Explanations | [feature_importance](figures/feature_importance.png), [shap_summary](figures/shap_summary.png), [answer_effects](figures/answer_effects.png), [single_explanation](figures/single_explanation.png) |
| 14. Barriers | [barriers_by_persona_grid](figures/barriers_by_persona_grid.png) |
| 15. Fairness | [subgroup_fairness](figures/subgroup_fairness.png) |
| 16. Incomplete questionnaires | [completeness_bias](figures/completeness_bias.png) |
