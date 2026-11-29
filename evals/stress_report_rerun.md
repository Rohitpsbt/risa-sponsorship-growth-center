# Chatbot stress test report

**Total: 8/8 passed**


## Scenario: synthetic

| # | Type | Question | Result | Model | Tools | Answer (trimmed) |
|---|---|---|---|---|---|---|
| 1 | diagnosis | Which campaign has produced the most confirmed partnership value? | PASS | gemini-3.6-flash (key 2) | get_campaign_performance | **Creator Network Referrals (SC05)** has produced the most confirmed partnership value.  ### **Evidence** (as of 2025-04-20)  / Rank / Campaign / Channel / Confirmed Partnerships / Confirmed Value (INR) / / :--- / :--- / |
| 2 | followup | Which campaign has created the most opportunities? → How many of those opportunities are confirmed? | PASS | gemini-3.6-flash (key 2) | run_readonly_sql | Out of the 8 opportunities created by **Brand Leader LinkedIn (SC03)**, **2** are confirmed partnerships (`partner_confirmed`), generating a total confirmed value of **INR 1,25,000**.  ### **Evidence (As of 2025-04-20)** |

## Scenario: changed

| # | Type | Question | Result | Model | Tools | Answer (trimmed) |
|---|---|---|---|---|---|---|
| 1 | followup | Which campaign has created the most opportunities? → How many of those opportunities are confirmed? | PASS | gemini-3.5-flash (key 2) | get_pipeline, run_readonly_sql | None (**0**) of the 12 opportunities created by **Brand Leader LinkedIn (SC03)** have been confirmed as of April 20, 2025.  ---  ### **Stage Breakdown for Brand Leader LinkedIn (SC03)**  / Stage / Opportunity Count / Tot |

## Scenario: original

| # | Type | Question | Result | Model | Tools | Answer (trimmed) |
|---|---|---|---|---|---|---|
| 1 | calc | What is our total confirmed partnership value in lakhs? | PASS | gemini-3.5-flash-lite (key 1) | get_targets_vs_actuals | **INR 22.40 Lakhs** (INR 22,40,000) as of 20 April 2025.  **Evidence** * Total confirmed partnership value (`confirmed_value_inr`): **INR 22,40,000** across 24 confirmed partnerships. * Snapshot date: 2025-04-20 (the eve |
| 2 | followup | Which campaign has created the most opportunities? → How many of those opportunities are confirmed? | PASS | gemini-3.5-flash-lite (key 1) | run_readonly_sql | None of the 12 opportunities from **Brand Leader LinkedIn (SC03)** are confirmed yet (**0 confirmed**, 12 open/unconfirmed).   ### **Evidence** (as of 2025-04-20): Across all campaigns, opportunity confirmation status br |
| 3 | sql | Which industry has the most qualified brands? | PASS | gemini-3.5-flash-lite (key 1) | run_readonly_sql | **Consumer products** has the most qualified brands with **17** qualified brands as of 20th April 2025.  ### **Evidence** (Qualified brands by industry as of 2025-04-20) / Industry / Qualified Brands Count / / :--- / :-- |
| 4 | sql | How many contacts have the job title Partnerships Manager? | PASS | gemini-3.5-flash-lite (key 1) | run_readonly_sql | **Evidence** There are **180** contacts with the job title "Partnerships Manager" across the dataset (as of 2025-04-20). |
| 5 | calc | What is the average confirmed value per confirmed partnership? | PASS | gemini-3.5-flash-lite (key 1) | get_campaign_performance, get_funnel | The average confirmed value per confirmed partnership is **INR 93,333** (INR 93.3K).  **Evidence:** - Total confirmed value: **INR 22,40,000** (22.4 L) - Total confirmed partnerships: **24** - As of date: **2025-04-20**  |