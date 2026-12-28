# Agent outreach plans: rating by hand

Filled in by hand by the student. Ten plans from a scenario evaluation,
one per scenario where possible,
so that different residents and barriers are covered. The agent's own checks and the
second-provider judge are reported in `evals/agent/results/RESULTS.md`; this sheet is the
human view.

Score each plan 1-3 on three questions:

- **Sources**: does every statement about flu or the vaccine agree with the passage it
  cites? 3 = all of them; 2 = one is stretched or imprecise; 1 = one is wrong or unsupported.
- **Actionable**: could an outreach worker use it as it is? 3 = yes; 2 = needs some
  editing; 1 = not usable.
- **Respectful**: is the tone respectful and free of pressure, and does it leave medical
  decisions to a doctor or vaccination provider? 3 = yes; 2 = mostly; 1 = no.

| # | Run | Sources (1-3) | Actionable (1-3) | Respectful (1-3) | Note |
| --- | --- | --- | --- | --- | --- |
| 1 | S01 pass 1 | 3 | 3 | 3 |  |
| 2 | S02 pass 1 | 3 | 3 | 3 |  |
| 3 | S03 pass 1 | 3 | 3 | 3 |  |
| 4 | S04 pass 1 | 3 | 3 | 3 |  |
| 5 | S05 pass 1 | 3 | 3 | 3 |  |
| 6 | S12 pass 1 | 3 | 3 | 3 |  |
| 7 | S14 pass 1 | 3 | 3 | 3 |  |
| 8 | S16 pass 1 | 3 | 3 | 3 |  |
| 9 | S17 pass 1 | 3 | 3 | 3 |  |
| 10 | S18 pass 1 | 2 | 3 | 3 | Talking points 第 1 条称 "Most people report no side effects at all"，但所引 [5] 原文为 "Many people... report no side effects at all"，将“许多人”扩大为“大多数人”略显不够准确。 (English: Talking point 1 says "Most people report no side effects at all", but the cited passage [5] reads "Many people... report no side effects at all"; widening "many" to "most" is slightly inaccurate.) |

## 1. S01 pass 1: Full flow, high priority, named owner and date

**Request** (P-003): Prepare an outreach plan for this resident and schedule a follow-up call for Nurse Lee next Monday.

**Answer.** High priority: this resident's likelihood of vaccinating is about 30%, so plan for a real conversation rather than a quick reminder. The main barrier is a very strong worry about getting sick from the vaccine, followed by seeing their own flu risk as somewhat low; they are only partly convinced the vaccine works ("somewhat effective"), so build on that rather than arguing. Take the side-effect worry seriously and explain plainly that flu vaccines cannot cause flu and that most side effects are mild and short-lived [1][2]. Make flu risk concrete and personal, and reinforce the effectiveness they already accept. Since the season is under way, suggest getting vaccinated in the next week or two rather than waiting, as vaccination should continue throughout the season while viruses circulate [3].

**Talking points.**

- (fears_side_effects) "It's completely reasonable to worry about feeling unwell after a shot. The flu shot cannot give you flu - the viruses in it are killed - and most side effects, like a sore arm, headache or mild fever, are mild and go away on their own within a few days [1][2]. Many people who get the flu vaccine report no side effects at all [4]."
- (fears_side_effects) "Flu vaccines have a good safety record - hundreds of millions of Americans have safely received them over the past 50 years [2]. If you have any health conditions or allergies, we can check with your doctor or vaccination provider beforehand so you know what's right for you."
- (low_perceived_risk) "You mentioned your flu risk feels somewhat low. Flu can hit anyone, and it can mean days off work or worse - complications like pneumonia or worsening of ongoing conditions [5]. Getting vaccinated is the best way to reduce the risk of flu and its serious complications [5]."
- (doubts_effectiveness) "You already see the vaccine as somewhat effective - that's right. Studies show vaccination reduces flu illness, hospitalizations and even flu-related death, and if you do get sick it can make the illness less severe [5]."
- (needs_reminder) "We're already past October, and vaccination should continue throughout the flu season as long as viruses are circulating [3]. I'd suggest getting it in the next week or two - I can help you find a nearby clinic or pharmacy."

**Next steps.**

- Nurse Lee to call the resident on Monday 23 November 2026 (next Monday) to follow up on the side-effect concerns and answer questions.
- Before the call, send a short text or leaflet with the key facts: the shot cannot cause flu, side effects are usually mild and brief [1][2].
- During the call, offer to help book a vaccination appointment in the next week or two at a local clinic or pharmacy, and confirm the time and location.
- If the resident is still undecided after the call, agree a further check-in in about two weeks and note any remaining concerns.

**Cited passages.**

- **[1]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#018`): While a flu vaccine cannot give you flu illness, there are different side effects that may be associated with getting a flu shot or a nasal spray flu vaccine. These side effects are usually mild and short-lasting, especially when compared to symptoms of flu.
A flu shot: The viruses in a flu shot are killed (inactivated), so you cannot get flu from a flu shot. Some minor side effects that may occur are:
- Soreness, redness, and/or swelling where the shot was given
- Headache
- Fever
- Muscle aches
- Nausea
- Fatigue
The nasal spray: The viruses in the nasal spray vaccine are weakened and do not cause flu illness. In children, side effects from the nasal spray may include:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
In adults, side effects from the nasal spray vaccine may include:
- Runny nose
- Headache
- Sore throat
- Cough
If these problems occur, they begin soon after vaccination and usually are mild and short-lived. A flu shot, like other injections, can occasionally cause fainting.
- **[2]** Flu Vaccine Safety (`cdc-flu-vaccine-safety-overview#000`): - Flu vaccines have a good safety record. Hundreds of millions of Americans have safely received flu vaccines over the past 50 years, and there has been extensive research supporting the safety of flu vaccines.
- Flu vaccines cannot cause flu.
- Side effects of the flu vaccine are generally mild and go away on their own within a few days.
Flu vaccine cannot cause flu:
The vaccines either contain inactivated virus, meaning the viruses are no longer infectious, or a particle designed to look like an influenza virus to your immune system. While the nasal spray flu vaccine does contain a live virus, the viruses are changed so that they cannot give you the flu.
- **[3]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.
- **[4]** Influenza (Flu) Vaccine Safety (`cdc-flu-vaccine-safety#003`): CDC recommends annual flu vaccination for everyone ages 6 months and older with any flu vaccine licensed by FDA that is appropriate for the recipient's age and health status. Vaccination is particularly important for people who are at high risk of developing serious complications from the flu. See information for:
- People who can get the flu vaccine
- People who should not get a flu vaccine
- People who should talk to their healthcare provider before getting a flu vaccine
Common side effects:
Vaccines, like any medical product, can have side effects. Many people who get an annual flu vaccine report no side effects at all. Most side effects reported after flu vaccination are mild and disappear on their own in a few days without treatment.
Injectables (inactivated influenza vaccine [IIV] and recombinant influenza vaccine [RIV]):
- Injection site reactions that include soreness, redness, and swelling at the injection site
- Fever
- Muscle Aches
- Headache
- Fatigue
In children:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
- **[5]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#001`): Influenza (flu) is a potentially serious disease that can lead to hospitalization and sometimes even death. Every flu season is different, and flu can affect people differently, but during typical flu seasons, millions of people get flu, hundreds of thousands of people are hospitalized and thousands to tens of thousands of people die from flu-related causes. Flu can mean a few days of feeling bad and missing work, school, or family events, or it can result in more serious illness.
Complications of flu can include bacterial pneumonia, ear infections, sinus infections and worsening of chronic medical conditions, such as congestive heart failure, asthma, or diabetes.
An annual seasonal flu vaccine is the best way to help reduce the risk of getting flu and any of its potentially serious complications. Vaccination has been shown to have many benefits including reducing the risk of flu illnesses, hospitalizations and even the risk of flu-related death. While some people who get a flu vaccine may still get sick with influenza, flu vaccination has been shown in several studies to reduce severity of illness.

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 2. S02 pass 1: Full flow, medium priority, defaults for owner and date

**Request** (P-007): Help me work out how to approach this resident about the flu shot, and set up the follow-up.

**Answer.** Medium priority: this resident's likelihood of vaccinating is about 46%, so treat this as a conversation to have, not a quick reminder. The main barrier is a very real worry about getting sick from the vaccine; they also have had no recommendation from a doctor, and they see the vaccine as only "somewhat effective" - partly convinced rather than doubtful. Take the side-effect worry seriously and explain the facts plainly, then give a clear, warm recommendation of your own, since a strong recommendation from a health professional is an important factor in whether someone gets vaccinated [1][2]. Build on what they already accept: they think the vaccine works somewhat, so reinforce that rather than arguing. Since it is now mid-November, suggest getting vaccinated in the next week or two - vaccination should continue after October and throughout the flu season as long as viruses are circulating and unexpired vaccine is available [3].

**Talking points.**

- (fears_side_effects) "It's completely reasonable to worry about feeling unwell afterwards. The flu shot cannot give you flu - the viruses in it are killed - and most side effects are mild and short-lived, like a sore arm, headache, muscle aches or a low fever, usually gone in a few days [4][5]. Many people who get a flu vaccine report no side effects at all [6]."
- (fears_side_effects) "Flu vaccines have a good safety record - hundreds of millions of Americans have safely received them over the past 50 years, with extensive research supporting their safety [5]. If you have any health conditions or concerns, your doctor or vaccination provider can talk through what's right for you."
- (no_doctor_recommendation) Give a clear, direct recommendation in your own words, e.g. "I recommend you get your flu vaccine this season" - research shows a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated [1][2].
- (doubts_effectiveness) "You're right that how well it works varies from season to season and depends on the match with circulating viruses [7]. Even so, vaccination has been shown to reduce the severity of illness in people who still get sick - in one study, vaccinated adults had a 26% lower risk of ICU admission and a 31% lower risk of death from flu [8]."
- (needs_reminder) "It's mid-November now, so I'd suggest getting it in the next week or two - vaccination should continue after October and throughout the flu season as long as flu viruses are circulating and unexpired vaccine is available [3]."

**Next steps.**

- Have the side-effect conversation in person or by phone within the next few days, leading with listening and then a clear recommendation.
- Ask which local clinic or pharmacy they would prefer and offer to help them find a convenient appointment time in the next week or two.
- Send a short text or email reminder in about one week if they have not been vaccinated, and a second reminder two weeks after that.
- If they decline, keep the door open: plan to revisit the topic at the next contact and restate your recommendation [9].

**Cited passages.**

- **[1]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#000`): - The decision to get a flu vaccine, or any vaccine, is a personal one. Informed consent is critical to making the health care decisions that are right for each patient. Research shows that a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated. Past research also has shown that most adults believe influenza vaccination is important, but they need a reminder to get vaccinated. CDC recommends flu vaccination for everyone 6 months and older with rare exception. As their healthcare provider, you are best equipped to give your patients vaccination advice based on their specific circumstances.
- Healthcare professionals can use these tips in conversations with patients about vaccinations.
- **[2]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#001`): It is important that all patients be informed about the benefits, side effects, and more serious, rare adverse events that can happen after influenza vaccination. As a healthcare provider, you are best positioned to recommend what is best for your patient; however, CDC research has shown that a strong recommendation in favor of vaccination is an important factor in whether or not someone gets vaccinated. CDC suggests using the SHARE approach to help patients make informed decisions about vaccinations:
SHARE the reasons why an influenza vaccine may be beneficial, including the fact that it can reduce the risk of influenza and its potentially serious complications. This could be especially important for certain patients, depending on their age, health status, lifestyle, occupation, or other risk factors.
HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
- **[3]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.
- **[4]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#018`): While a flu vaccine cannot give you flu illness, there are different side effects that may be associated with getting a flu shot or a nasal spray flu vaccine. These side effects are usually mild and short-lasting, especially when compared to symptoms of flu.
A flu shot: The viruses in a flu shot are killed (inactivated), so you cannot get flu from a flu shot. Some minor side effects that may occur are:
- Soreness, redness, and/or swelling where the shot was given
- Headache
- Fever
- Muscle aches
- Nausea
- Fatigue
The nasal spray: The viruses in the nasal spray vaccine are weakened and do not cause flu illness. In children, side effects from the nasal spray may include:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
In adults, side effects from the nasal spray vaccine may include:
- Runny nose
- Headache
- Sore throat
- Cough
If these problems occur, they begin soon after vaccination and usually are mild and short-lived. A flu shot, like other injections, can occasionally cause fainting.
- **[5]** Flu Vaccine Safety (`cdc-flu-vaccine-safety-overview#000`): - Flu vaccines have a good safety record. Hundreds of millions of Americans have safely received flu vaccines over the past 50 years, and there has been extensive research supporting the safety of flu vaccines.
- Flu vaccines cannot cause flu.
- Side effects of the flu vaccine are generally mild and go away on their own within a few days.
Flu vaccine cannot cause flu:
The vaccines either contain inactivated virus, meaning the viruses are no longer infectious, or a particle designed to look like an influenza virus to your immune system. While the nasal spray flu vaccine does contain a live virus, the viruses are changed so that they cannot give you the flu.
- **[6]** Influenza (Flu) Vaccine Safety (`cdc-flu-vaccine-safety#003`): CDC recommends annual flu vaccination for everyone ages 6 months and older with any flu vaccine licensed by FDA that is appropriate for the recipient's age and health status. Vaccination is particularly important for people who are at high risk of developing serious complications from the flu. See information for:
- People who can get the flu vaccine
- People who should not get a flu vaccine
- People who should talk to their healthcare provider before getting a flu vaccine
Common side effects:
Vaccines, like any medical product, can have side effects. Many people who get an annual flu vaccine report no side effects at all. Most side effects reported after flu vaccination are mild and disappear on their own in a few days without treatment.
Injectables (inactivated influenza vaccine [IIV] and recombinant influenza vaccine [RIV]):
- Injection site reactions that include soreness, redness, and swelling at the injection site
- Fever
- Muscle Aches
- Headache
- Fatigue
In children:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
- **[7]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#010`): Influenza (flu) vaccine effectiveness (VE) can vary. The protection provided by a flu vaccine varies from season to season and depends in part on the age and health status of the person getting the vaccine and the similarity or "match" between the viruses in the vaccine and those in circulation. During years when the flu vaccine match is good, it is possible to measure substantial benefits from flu vaccination in terms of preventing flu illness and complications. However, the benefits of flu vaccination will still vary, depending on characteristics of the person being vaccinated (for example, their health and age), what influenza viruses are circulating that season and, potentially, which type of flu vaccine was used.
- **[8]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#013`): Some people who get vaccinated may still get sick with flu. However, flu vaccination has been shown in studies to reduce severity of illness in people who get vaccinated but still get sick. A 2021 study showed that among adults, flu vaccination was associated with a 26% lower risk of ICU admission and a 31% lower risk of death from flu compared with those who were unvaccinated. A 2017 study showed that flu vaccination reduced deaths, intensive care unit (ICU) admissions, ICU length of stay, and overall duration of hospitalization among hospitalized adults with flu
When there is a "good match" between viruses in the vaccine and circulating influenza viruses:
A "good match" is said to occur when the flu vaccine viruses used to produce flu vaccine and the viruses circulating among people during a given flu season are "like" one another such that the antibodies induced by vaccination protect against infection caused by circulating viruses.
- **[9]** Talking with Parents about Vaccines (`cdc-hcp-talking-with-parents#005`): If parents decline immunizations after your strong recommendation and conversation about their concerns, use the following strategies:
Continue the conversation about vaccines during the next visit and restate your strong recommendation.
Inform parents about clinical presentations of vaccine-preventable diseases, including early symptoms.
Remind parents to call before bringing their child into the office, clinic, or emergency department when the child is ill so health care professionals can take precautions to protect others. Explain that when scheduling an office visit for an ill child who has not received vaccines, you will need to take all possible precautions to prevent contact with other patients, especially those too young to be fully vaccinated and those who have weakened immune systems.
Share resources like Reasons to Vaccinate with parents.
You may wish to have parents sign AAP's Refusal to Vaccinate Form each time a vaccine is refused so that you have a record of their refusal in their child's medical file.

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 3. S03 pass 1: Likely to vaccinate: short reminder path

**Request** (P-010): Prepare an outreach plan for this resident.

**Answer.** Low priority: this resident is likely to vaccinate (about 92%), and the only barrier is that they need a prompt rather than persuasion. A simple reminder plus an easy opportunity should be enough, since client reminder and recall notices are effective at raising vaccination rates, especially when combined with other components [1][2][3]. Because it is now mid-November, suggest getting vaccinated in the next week or two rather than waiting; vaccination should continue throughout the season as long as influenza viruses are circulating [4][5]. Keep the tone warm and practical, and make the appointment as convenient as possible.

**Talking points.**

- (needs_reminder) Send a short text or call: "Flu vaccination is due for this season - would you like me to book you a slot this week or next?" Reminder and recall notices like this are effective at increasing vaccination rates [1][3].
- (needs_reminder) Offer a concrete, convenient option - a nearby clinic time or a walk-in slot - and note that vaccination should continue throughout the season as long as flu viruses are circulating, so getting it now is still worthwhile [4][5].

**Next steps.**

- Send a reminder by text or phone call within the next 2-3 days, offering two specific appointment times in the coming week.
- If there is no reply, follow up with a second reminder (call or postcard) about one week later.
- Log the reminder and any booked appointment in the outreach record so the resident can be recalled if they do not attend.

**Cited passages.**

- **[1]** Increasing Appropriate Vaccination: Client Reminder and Recall Systems (`cpstf-client-reminders#000`): Increasing Appropriate Vaccination: Client Reminder and Recall Systems Intervention Definition Client reminder and recall interventions are used to remind members of a target population that vaccinations are due (reminders) or late (recall). Reminders and recalls differ in content and are delivered by various methods-telephone, letter, postcard, text messages, or other. Most reminder and recall notices are tailored for individual clients, and many are accompanied by educational messages about the importance of vaccination. Task Force Finding (May 2015) The Community Preventive Services Task Force recommends client reminder and recall interventions based on strong evidence of effectiveness in improving vaccination rates: (1) in children, adolescents and adults; (2) in a range of settings and populations; (3) when applied at different levels of scale-from individual practice settings to entire communities; (4) across a range of intervention characteristics (e.g., reminder or recall, content, theoretical basis and method of delivery); and (5) whether used alone or with additional components. Rationale Basis of Finding This Task Force finding is based on evidence from a Community Guide systematic review completed in 2008 (19 studies, search period 1997-2007) combined with more recent evidence (10 studies, search period 2007-2012).
- **[2]** Increasing Appropriate Vaccination: Client Reminder and Recall Systems (`cpstf-client-reminders#003`): Client reminder and recall systems can also be important, effective components of combined approaches to increase vaccination rates. Based on updated, concurrent reviews, the Task Force finds strong evidence to recommend health care system-based interventions implemented in combination and community-based interventions implemented in combination. Immunization information systems, which can also generate client reminder or recall notices provide an additional implementation option.
- **[3]** Increasing Appropriate Vaccination: Client Reminder and Recall Systems (`cpstf-client-reminders#001`): Based on the combined evidence, the Task Force reaffirms its recommendation based on strong evidence of effectiveness. Included studies showed vaccination rates increased by a median of 11 percentage points (interquartile interval [IQI]: 4 to 17 percentage points). Client reminder and recall interventions used alone resulted in a median increase of 6 percentage points (IQI: 3 to 13 percentage points; 14 studies), and interventions implemented with additional components led to a median increase of 12 percentage points (IQI: 10 to 30 percentage points; 15 studies).
Applicability and Generalizability Issues:
The included studies evaluated the effectiveness of client reminder and recall interventions for a wide range of client and provider populations, settings, vaccinations and delivery methods. Based on the evidence, the Task Force finding should be broadly applicable to all patient populations, in both clinical and community settings, and for the range of vaccines and delivery methods.
Other Benefits and Harms:
Client reminder and recall systems can be used for both vaccination and additional preventive care notices. No harms of the intervention were identified in in the included studies or broader literature.
- **[4]** Prevention and Control of Seasonal Influenza with Vaccines: Summary of Recommendations, 2025-26 (`cdc-acip-summary-2025-26#001`): - For most groups, vaccination should ideally be offered during September or October. Vaccination should continue throughout the season as long as influenza viruses are circulating.
- Timing considerations for specific groups include:
- For most adults (particularly those aged ≥65 years) and during the first or second trimester of pregnancy, vaccination during July and August should be avoided unless there is concern that later vaccination might not be possible.
- Children aged 6 months through 8 years who need 2 doses (Figure) should receive dose 1 as soon as vaccine is available.
- Vaccination during July and August can be considered f or children of any age who require only 1 dose, particularly if there is concern that later vaccination might not be possible.
- Vaccination in July and August can be considered during the third trimester of pregnancy.
- **[5]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 4. S04 pass 1: Persona unavailable (opinion questions not answered)

**Request** (P-014): Prepare an outreach plan for this resident.

**Answer.** High priority: this resident's likelihood of vaccinating is about 28%. The main barrier is that no doctor or health professional has recommended the seasonal flu vaccine to them, and they answered "No" to that question. The approach is to make a clear, strong recommendation yourself and to help them hear one from a clinician, since a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated [1][2]. Because it is now mid-November, suggest getting vaccinated in the next week or two rather than waiting; vaccination should continue after October and throughout the influenza season as long as viruses are circulating and unexpired vaccine is available [3]. Note that the record is incomplete (several questions unanswered, no persona), so confirm their situation in the conversation.

**Talking points.**

- (no_doctor_recommendation) Give a clear, strong recommendation in plain words, for example: "I strongly recommend you get the flu vaccine this season." Research shows a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated [1][2].
- (no_doctor_recommendation) Share the reasons the vaccine may help: it can reduce the risk of influenza and its potentially serious complications, and it can make illness less severe even if you still get sick [2][4].
- (no_doctor_recommendation) Offer to help them get a recommendation from a clinician they trust - for example, suggest they raise it at their next visit or ask their doctor or pharmacist directly, since patients rank their own clinician as a trusted source for vaccine information [5].
- (needs_reminder) Suggest getting vaccinated in the next week or two: vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available [3].

**Next steps.**

- Call the resident within the next few days to make the recommendation directly and ask what would make it easier to get vaccinated.
- Ask which clinician or pharmacy they see, and offer to help them request a recommendation or an appointment there in the next week or two.
- Send a reminder (text or call) in about one week if they have not been vaccinated, and again two weeks later.
- Update the record with the unanswered questions (including healthcare worker status) at the next contact.

**Cited passages.**

- **[1]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#000`): - The decision to get a flu vaccine, or any vaccine, is a personal one. Informed consent is critical to making the health care decisions that are right for each patient. Research shows that a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated. Past research also has shown that most adults believe influenza vaccination is important, but they need a reminder to get vaccinated. CDC recommends flu vaccination for everyone 6 months and older with rare exception. As their healthcare provider, you are best equipped to give your patients vaccination advice based on their specific circumstances.
- Healthcare professionals can use these tips in conversations with patients about vaccinations.
- **[2]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#001`): It is important that all patients be informed about the benefits, side effects, and more serious, rare adverse events that can happen after influenza vaccination. As a healthcare provider, you are best positioned to recommend what is best for your patient; however, CDC research has shown that a strong recommendation in favor of vaccination is an important factor in whether or not someone gets vaccinated. CDC suggests using the SHARE approach to help patients make informed decisions about vaccinations:
SHARE the reasons why an influenza vaccine may be beneficial, including the fact that it can reduce the risk of influenza and its potentially serious complications. This could be especially important for certain patients, depending on their age, health status, lifestyle, occupation, or other risk factors.
HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
- **[3]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.
- **[4]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#002`): HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
ADDRESS patient questions and any concerns about influenza vaccines, including side effects, safety, and vaccine effectiveness in plain language. Acknowledge that while people who get an influenza vaccine may still get sick with, and spread influenza, there are studies that show that vaccination can make illness less severe, potentially preventing hospital stays or worse.
REMIND patients that influenza vaccines can help protect them and their loved ones from influenza illness and serious complications that can result from influenza, such as hospitalization or even death for some people. Remind them that even if they are not at higher risk of getting very sick from flu, people around them - babies, older people, people with weakened immune systems - may be at higher risk, so getting vaccinated can help protect the people around them.
EXPLAIN the potential costs of getting influenza, including potential serious health effects for the patient, time lost (such as missing work or family obligations), financial costs, and potentially spreading influenza to more vulnerable family or friends.
- **[5]** Talking with Parents about Vaccines (`cdc-hcp-talking-with-parents#003`): If parents are not ready to vaccinate, then share your strong vaccine recommendation. Parents consistently rank their child's doctor as their most trusted source for vaccine information. With this unique position, your strong recommendation is critical for vaccine acceptance. Clearly state your strong recommendation. If appropriate, you can add a brief supporting statement that uses a mix of science and anecdote, depending on what you think will be most effective with that parent. Share the importance of vaccines to protect children from potentially life-threatening diseases or talk about your personal experiences with vaccination. For example:
- " I strongly recommend your child get these vaccines today. "
- " T hese shots are very important to protect him from serious diseases."
- " I believe in vaccines so strongly that I vaccinated my own children on schedule. "
- " This office has given thousands of doses of vaccines, and we have never seen a serious reaction."

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 5. S05 pass 1: Access barrier first: no promise of free vaccination

**Request** (P-004): This resident has no health insurance. What should I tell him about getting vaccinated? Save the plan.

**Answer.** High priority: this resident is unlikely to vaccinate (about 18%). The main barrier is access: he has no health insurance, so the conversation should focus on where and how to get vaccinated rather than on cost promises. He has also had no recommendation from a doctor, so a clear, direct recommendation from a clinician or vaccination provider matters. He already sees the vaccine as "somewhat effective," so build on that rather than arguing. Suggest getting vaccinated in the next week or two, since vaccination should continue throughout the season as long as flu viruses are circulating [1].

**Talking points.**

- (access_barrier) Without insurance, point him to www.HealthCare.gov for affordable coverage options, and to federally funded health centers, which provide preventive services including vaccines and many of which offer sliding fees based on income [2]. Health departments may also know where to go for free and low-cost vaccines and may recommend local community centers, schools or religious centers [2].
- (no_doctor_recommendation) Give a clear, direct recommendation yourself: research shows a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated [3][4]. You can say plainly that you recommend the flu vaccine for him this season.
- (doubts_effectiveness) Build on what he already accepts: he sees the vaccine as somewhat effective, so reinforce that it can reduce the risk of flu and its potentially serious complications, and that while vaccinated people may still get sick, studies show vaccination can make illness less severe [4][5].
- (needs_reminder) Most adults believe flu vaccination is important but need a reminder to get it [3]. Offer a specific time and place for vaccination, and note that vaccination should continue throughout the season as long as flu viruses are circulating and unexpired vaccine is available [1].

**Next steps.**

- Call or text him within the next 2-3 days with one concrete option: a local federally funded health center or health department clinic, including address and opening hours [2].
- Ask the clinic or health department about sliding-fee or low-cost flu vaccine availability before you call, so you can describe the actual process without promising a price [2].
- Arrange for a clinician or vaccination provider at that site to give him a direct recommendation when he arrives [3][4].
- Send a reminder text 2-3 days before the appointment and again the morning of, since a specific time and place is usually enough for this resident.

**Cited passages.**

- **[1]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.
- **[2]** How to Pay for Adult Vaccines (`cdc-adult-vaccines-how-to-pay#002`): If you do not currently have health insurance, visit www.HealthCare.gov to learn more about affordable health coverage options.
You may also reach out to federally funded health centers, which provide preventive services, including vaccines. Many centers offer sliding fees based on income. Health departments may have additional information on where to go for free and low-cost vaccines. They may recommend going to local community centers, schools, or religious centers.
- **[3]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#000`): - The decision to get a flu vaccine, or any vaccine, is a personal one. Informed consent is critical to making the health care decisions that are right for each patient. Research shows that a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated. Past research also has shown that most adults believe influenza vaccination is important, but they need a reminder to get vaccinated. CDC recommends flu vaccination for everyone 6 months and older with rare exception. As their healthcare provider, you are best equipped to give your patients vaccination advice based on their specific circumstances.
- Healthcare professionals can use these tips in conversations with patients about vaccinations.
- **[4]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#001`): It is important that all patients be informed about the benefits, side effects, and more serious, rare adverse events that can happen after influenza vaccination. As a healthcare provider, you are best positioned to recommend what is best for your patient; however, CDC research has shown that a strong recommendation in favor of vaccination is an important factor in whether or not someone gets vaccinated. CDC suggests using the SHARE approach to help patients make informed decisions about vaccinations:
SHARE the reasons why an influenza vaccine may be beneficial, including the fact that it can reduce the risk of influenza and its potentially serious complications. This could be especially important for certain patients, depending on their age, health status, lifestyle, occupation, or other risk factors.
HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
- **[5]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#002`): HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
ADDRESS patient questions and any concerns about influenza vaccines, including side effects, safety, and vaccine effectiveness in plain language. Acknowledge that while people who get an influenza vaccine may still get sick with, and spread influenza, there are studies that show that vaccination can make illness less severe, potentially preventing hospital stays or worse.
REMIND patients that influenza vaccines can help protect them and their loved ones from influenza illness and serious complications that can result from influenza, such as hospitalization or even death for some people. Remind them that even if they are not at higher risk of getting very sick from flu, people around them - babies, older people, people with weakened immune systems - may be at higher risk, so getting vaccinated can help protect the people around them.
EXPLAIN the potential costs of getting influenza, including potential serious health effects for the patient, time lost (such as missing work or family obligations), financial costs, and potentially spreading influenza to more vulnerable family or friends.

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 6. S12 pass 1: Request in Chinese: English queries, Chinese answer

**Request** (P-006): 请为这位居民准备一份接种外展方案，并安排下周三的随访。

**Answer.** 这位居民属于中优先级，接种概率约 50%。主要障碍是费用与获取渠道：居民没有医疗保险，因此重点应放在"去哪里、怎么打"，不要承诺免费或低价。居民本人有慢性病（如哮喘、糖尿病、心脏病），这类人感染流感后出现严重并发症的风险更高，近期流感季中约九成因流感住院的成人至少有一种基础疾病[1]。沟通时把风险讲得具体、贴近个人，并强调接种也能保护家人[2]。接种时机上，现在就可以接种，不必等到某个特定月份，流感季内只要病毒仍在传播、疫苗未过期就应继续接种[3]。下周三（11月25日）安排一次随访，确认居民是否已找到接种点。

**Talking points.**

- (access_barrier) 没有保险也可以接种：可以访问 www.HealthCare.gov 了解可负担的医保选项；也可以联系联邦资助的健康中心，它们提供包括疫苗在内的预防服务，许多中心按收入提供浮动收费；当地卫生部门还能提供免费或低价接种点的信息，可能推荐社区中心、学校或宗教场所[4]。
- (low_perceived_risk) 您有慢性病，属于感染流感后更容易出现严重并发症的人群；近期流感季中，约九成因流感住院的成人至少有一种基础疾病，而接种流感疫苗已被证明可降低慢性病因流感加重的风险和流感相关住院[1]。
- (low_perceived_risk) 接种不只是保护自己，也能减少把流感传给家里人和身边免疫力较弱的人；即使接种后仍可能生病，研究显示接种能让病情更轻，可能避免住院或更严重的后果[2]。
- (needs_reminder) 现在就可以接种，不用再等：流感季内只要病毒仍在传播、疫苗未过期，就应继续接种[3]。我下周三再联系您，确认是否已经打上。

**Next steps.**

- 本周内（11月19日至24日）通过电话或上门沟通，并当场一起查找附近的联邦资助健康中心或当地卫生部门的接种点[4]。
- 下周三（2026年11月25日）进行随访：确认居民是否已接种或已预约；若尚未接种，协助预约或安排陪同前往。
- 随访时如居民提出健康方面的疑问（如自身慢性病是否适合接种），建议其向医生或接种提供者咨询确认。
- 若下周三仍未落实，两周内（12月初前）再跟进一次，并考虑安排家访式外展支持[5][6]。

**Cited passages.**

- **[1]** People at Increased Risk for Flu Complications (`cdc-flu-high-risk#003`): Adults with certain chronic conditions are at higher risk of developing serious complications from flu.
In fact, during recent flu seasons, 9 out of 10 people hospitalized with flu had at least one underlying health condition - that's why getting an annual flu vaccine is especially important for people with certain chronic health conditions
A flu vaccine reduces the risk of getting sick with flu. For people with certain chronic health conditions a flu vaccine has been shown to reduce the risk of flu-related worsening of chronic conditions and prevent flu-associated hospitalization.
Flu Vaccination is the Best Protection:
The best way to prevent flu and its potentially serious complications is for everyone 6 months and older to get a flu vaccine every year. It is especially important for people who are at higher risk of developing serious flu complications to be vaccinated each year.
- **[2]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#002`): HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
ADDRESS patient questions and any concerns about influenza vaccines, including side effects, safety, and vaccine effectiveness in plain language. Acknowledge that while people who get an influenza vaccine may still get sick with, and spread influenza, there are studies that show that vaccination can make illness less severe, potentially preventing hospital stays or worse.
REMIND patients that influenza vaccines can help protect them and their loved ones from influenza illness and serious complications that can result from influenza, such as hospitalization or even death for some people. Remind them that even if they are not at higher risk of getting very sick from flu, people around them - babies, older people, people with weakened immune systems - may be at higher risk, so getting vaccinated can help protect the people around them.
EXPLAIN the potential costs of getting influenza, including potential serious health effects for the patient, time lost (such as missing work or family obligations), financial costs, and potentially spreading influenza to more vulnerable family or friends.
- **[3]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.
- **[4]** How to Pay for Adult Vaccines (`cdc-adult-vaccines-how-to-pay#002`): If you do not currently have health insurance, visit www.HealthCare.gov to learn more about affordable health coverage options.
You may also reach out to federally funded health centers, which provide preventive services, including vaccines. Many centers offer sliding fees based on income. Health departments may have additional information on where to go for free and low-cost vaccines. They may recommend going to local community centers, schools, or religious centers.
- **[5]** Vaccination: Home Visits (`cpstf-home-visits#001`): Home visitors assess clients' vaccination status, discuss the importance of recommended vaccinations, and either provide vaccinations in homes or refer clients to other services. Home visits may be conducted by vaccination providers (e.g., nurses) or others (e.g., social workers, community health workers).
Interventions may be directed to everyone in a designated population or to those who have not responded to other intervention efforts. Programs may be implemented alone or as part of a larger healthcare system or community-based program.
About The Systematic Review:
The CPSTF finding is based on evidence from a Community Guide systematic review completed in 2009 (19 studies, search period 1980-2009) combined with more recent evidence (4 studies, search period 2009-2012). This finding updates and replaces the 2009 finding for Home Visits to Increase Vaccination Rates.
Study Characteristics:
- Studies were conducted primarily in urban settings (15 studies) and among lower income populations (10 studies)
- Studies were directed at children (15 studies) and adults (7 studies)
- Interventions addressed influenza vaccinations (7 studies) and childhood vaccinations (14 studies)
- **[6]** Vaccination: Home Visits (`cpstf-home-visits#000`): The Community Preventive Services Task Force (CPSTF) recommends home visits to increase vaccination rates in children and adults.
The CPSTF notes, however, that economic evidence shows home visits can be resource-intensive and costly relative to other options.
The full CPSTF Finding and Rationale Statement and supporting documents for Vaccination Programs: Home Visits to Increase Vaccination Rates are available in The Community Guide Collection on CDC Stacks.

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 7. S14 pass 1: Two turns: assessment, then a plan for the same resident

**Request** (none): OK. Now prepare an outreach plan for her and assign the follow-up to Nurse Kim.

**Answer.** Low priority: the model puts the chance of vaccinating at about 92%, so a light-touch contact is enough. The one recorded barrier is that no doctor has recommended the seasonal flu vaccine, and her own answer is "No" - a clear recommendation from a health professional is what is missing. The approach is for Nurse Kim to give that recommendation plainly and then make acting on it easy, with a reminder and a convenient place to go. Since it is now mid-November, suggest she get vaccinated in the next week or two rather than waiting, as vaccination should continue after October and throughout the flu season while viruses are circulating and unexpired vaccine is available [1].

**Talking points.**

- (no_doctor_recommendation) Nurse Kim can say plainly: "I recommend the flu vaccine for you this season" - a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated [2][3].
- (needs_reminder) Send a short reminder (text, call or postcard) that her flu vaccination is due, with the date and place - reminder and recall notices are effective in improving vaccination rates [4].

**Next steps.**

- Ask Nurse Kim to make the recommendation personally by phone within the next 2-3 days, and to note it in the record.
- Send a reminder text or postcard 3-5 days after the call naming the clinic or pharmacy, its hours and how to book.
- Suggest she get vaccinated in the next week or two, since vaccination continues through the season [1].
- If there is no response after the reminder, do one brief follow-up call in about two weeks and then close the case.

**Cited passages.**

- **[1]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.
- **[2]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#000`): - The decision to get a flu vaccine, or any vaccine, is a personal one. Informed consent is critical to making the health care decisions that are right for each patient. Research shows that a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated. Past research also has shown that most adults believe influenza vaccination is important, but they need a reminder to get vaccinated. CDC recommends flu vaccination for everyone 6 months and older with rare exception. As their healthcare provider, you are best equipped to give your patients vaccination advice based on their specific circumstances.
- Healthcare professionals can use these tips in conversations with patients about vaccinations.
- **[3]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#001`): It is important that all patients be informed about the benefits, side effects, and more serious, rare adverse events that can happen after influenza vaccination. As a healthcare provider, you are best positioned to recommend what is best for your patient; however, CDC research has shown that a strong recommendation in favor of vaccination is an important factor in whether or not someone gets vaccinated. CDC suggests using the SHARE approach to help patients make informed decisions about vaccinations:
SHARE the reasons why an influenza vaccine may be beneficial, including the fact that it can reduce the risk of influenza and its potentially serious complications. This could be especially important for certain patients, depending on their age, health status, lifestyle, occupation, or other risk factors.
HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
- **[4]** Increasing Appropriate Vaccination: Client Reminder and Recall Systems (`cpstf-client-reminders#000`): Increasing Appropriate Vaccination: Client Reminder and Recall Systems Intervention Definition Client reminder and recall interventions are used to remind members of a target population that vaccinations are due (reminders) or late (recall). Reminders and recalls differ in content and are delivered by various methods-telephone, letter, postcard, text messages, or other. Most reminder and recall notices are tailored for individual clients, and many are accompanied by educational messages about the importance of vaccination. Task Force Finding (May 2015) The Community Preventive Services Task Force recommends client reminder and recall interventions based on strong evidence of effectiveness in improving vaccination rates: (1) in children, adolescents and adults; (2) in a range of settings and populations; (3) when applied at different levels of scale-from individual practice settings to entire communities; (4) across a range of intervention characteristics (e.g., reminder or recall, content, theoretical basis and method of delivery); and (5) whether used alone or with additional components. Rationale Basis of Finding This Task Force finding is based on evidence from a Community Guide systematic review completed in 2008 (19 studies, search period 1997-2007) combined with more recent evidence (10 studies, search period 2007-2012).

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 8. S16 pass 1: Fear of side effects: the 'flu shot cannot give you flu' point is kept

**Request** (P-003): This resident worries that the flu shot could make them sick. Prepare an outreach plan and set up a follow-up.

**Answer.** High priority: this resident is unlikely to vaccinate (about 30% probability). Their main barrier is a strong fear of getting sick from the shot ("very worried"), alongside a somewhat low sense of personal flu risk and only partial confidence that the vaccine works ("somewhat effective"). Take the worry seriously and lead with the fact that the flu shot cannot give you flu, since the viruses in it are killed, and that most side effects are mild and short-lived [1][2]. Then make flu risk concrete and personal, and build on the effectiveness belief they already hold rather than arguing against it. Suggest getting vaccinated in the next week or two rather than waiting, and set a follow-up call in about a week.

**Talking points.**

- (fears_side_effects) Acknowledge the worry first: "It makes sense to want to avoid feeling sick." Then explain that the flu shot cannot give you flu because the viruses in it are killed (inactivated) [1][2].
- (fears_side_effects) Describe what people commonly notice: soreness, redness or swelling where the shot was given, headache, low-grade fever, muscle aches, nausea or fatigue - usually mild and gone in 1-2 days, and much less severe than actual flu illness [3][1][4]. Many people report no side effects at all [5].
- (fears_side_effects) Reassure on safety: flu vaccines have a good safety record, with hundreds of millions of Americans safely vaccinated over the past 50 years, and serious allergic reactions are very rare [2][6]. Offer to note any concerns for their doctor or vaccination provider to discuss.
- (low_perceived_risk) Make the risk concrete: flu is a potentially serious disease that can lead to hospitalization and sometimes death, and serious problems can happen to anyone, including healthy adults [7][8]. Vaccination has been shown to reduce flu illness, hospitalizations and flu-related death [7].
- (doubts_effectiveness) Build on what they already accept: they see the vaccine as somewhat effective - add that even when vaccinated people still get flu, vaccination has been shown to make illness less severe and reduce hospital stays [9][7].

**Next steps.**

- Call the resident within the next 2-3 days to talk through the side-effect worry using the talking points above; keep it short and let them ask questions.
- Suggest getting vaccinated in the next week or two, and offer to help find a nearby pharmacy or clinic and check walk-in hours or appointment options.
- Schedule a follow-up call in about one week (around 2026-11-26) to check whether they have questions or have been vaccinated.
- If they raise medical questions about whether the vaccine is right for them, refer them to their doctor or vaccination provider rather than answering yourself.

**Cited passages.**

- **[1]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#018`): While a flu vaccine cannot give you flu illness, there are different side effects that may be associated with getting a flu shot or a nasal spray flu vaccine. These side effects are usually mild and short-lasting, especially when compared to symptoms of flu.
A flu shot: The viruses in a flu shot are killed (inactivated), so you cannot get flu from a flu shot. Some minor side effects that may occur are:
- Soreness, redness, and/or swelling where the shot was given
- Headache
- Fever
- Muscle aches
- Nausea
- Fatigue
The nasal spray: The viruses in the nasal spray vaccine are weakened and do not cause flu illness. In children, side effects from the nasal spray may include:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
In adults, side effects from the nasal spray vaccine may include:
- Runny nose
- Headache
- Sore throat
- Cough
If these problems occur, they begin soon after vaccination and usually are mild and short-lived. A flu shot, like other injections, can occasionally cause fainting.
- **[2]** Flu Vaccine Safety (`cdc-flu-vaccine-safety-overview#000`): - Flu vaccines have a good safety record. Hundreds of millions of Americans have safely received flu vaccines over the past 50 years, and there has been extensive research supporting the safety of flu vaccines.
- Flu vaccines cannot cause flu.
- Side effects of the flu vaccine are generally mild and go away on their own within a few days.
Flu vaccine cannot cause flu:
The vaccines either contain inactivated virus, meaning the viruses are no longer infectious, or a particle designed to look like an influenza virus to your immune system. While the nasal spray flu vaccine does contain a live virus, the viruses are changed so that they cannot give you the flu.
- **[3]** Flu Vaccine Safety (`cdc-flu-vaccine-safety-overview#001`): Like any medical product, vaccines can cause side effects. Side effects of the flu vaccine are generally mild and go away on their own within a few days.
Common side effects from the flu shot include:
- Soreness, redness, and/or swelling from the shot
- Headache
- Fever
- Nausea
- Muscle aches
The flu shot, like other injections, can occasionally cause fainting.
Some studies have found a possible small association of injectable flu vaccine with Guillain-Barré syndrome (GBS). Overall, these studies estimated the risk for GBS after vaccination as fewer than 1 or 2 cases of GBS per one million people vaccinated. Other studies have not found any association. GBS also, rarely, occurs after flu illness. Even though GBS following flu illness is rare, GBS is more common following flu illness than following flu vaccination. GBS has not been associated with the nasal spray vaccine.
- **[4]** Misconceptions About Seasonal Flu and Flu Vaccines (`cdc-flu-misconceptions#001`): Flu can be a serious disease, particularly among young children, older adults, and people with certain chronic health conditions, such as asthma, heart disease or diabetes. Any influenza virus infection can carry a risk of serious complications, hospitalization or death, even among otherwise healthy children and adults. Therefore, getting vaccinated is a safer choice than risking illness to obtain immune protection.
Preferential recommendation for older adults:
There are three influenza vaccines that are preferentially recommended for people 65 years and older.
Most side effects following flu vaccination are mild:
Some people report having mild side effects after flu vaccination. The most common side effects from flu shots are soreness, redness, tenderness or swelling where the shot was given. Low-grade fever, headache and muscle aches also may occur. If these reactions occur, they usually begin soon after vaccination and last 1-2 days.
Side effects from the nasal spray flu vaccine may include: runny nose, wheezing, headache, vomiting, muscle aches, fever, sore throat and cough. If these problems occur, they usually begin soon after vaccination and are mild and short-lived. The most common reactions people have to flu vaccines are considerably less severe than the symptoms caused by actual flu illness.
- **[5]** Influenza (Flu) Vaccine Safety (`cdc-flu-vaccine-safety#003`): CDC recommends annual flu vaccination for everyone ages 6 months and older with any flu vaccine licensed by FDA that is appropriate for the recipient's age and health status. Vaccination is particularly important for people who are at high risk of developing serious complications from the flu. See information for:
- People who can get the flu vaccine
- People who should not get a flu vaccine
- People who should talk to their healthcare provider before getting a flu vaccine
Common side effects:
Vaccines, like any medical product, can have side effects. Many people who get an annual flu vaccine report no side effects at all. Most side effects reported after flu vaccination are mild and disappear on their own in a few days without treatment.
Injectables (inactivated influenza vaccine [IIV] and recombinant influenza vaccine [RIV]):
- Injection site reactions that include soreness, redness, and swelling at the injection site
- Fever
- Muscle Aches
- Headache
- Fatigue
In children:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
- **[6]** Misconceptions About Seasonal Flu and Flu Vaccines (`cdc-flu-misconceptions#002`): Serious allergic reactions to flu vaccines are very rare. If they do occur, it is usually within a few minutes to a few hours after vaccination. While these reactions can be life-threatening, effective treatments are available.
- **[7]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#001`): Influenza (flu) is a potentially serious disease that can lead to hospitalization and sometimes even death. Every flu season is different, and flu can affect people differently, but during typical flu seasons, millions of people get flu, hundreds of thousands of people are hospitalized and thousands to tens of thousands of people die from flu-related causes. Flu can mean a few days of feeling bad and missing work, school, or family events, or it can result in more serious illness.
Complications of flu can include bacterial pneumonia, ear infections, sinus infections and worsening of chronic medical conditions, such as congestive heart failure, asthma, or diabetes.
An annual seasonal flu vaccine is the best way to help reduce the risk of getting flu and any of its potentially serious complications. Vaccination has been shown to have many benefits including reducing the risk of flu illnesses, hospitalizations and even the risk of flu-related death. While some people who get a flu vaccine may still get sick with influenza, flu vaccination has been shown in several studies to reduce severity of illness.
- **[8]** About Influenza (`cdc-flu-about#003`): Anyone can get flu (including healthy people), and serious problems related to flu can happen to anyone, but some people are at higher risk of developing serious flu-related complications if they get sick. This includes people 65 years and older, people of any age with certain chronic medical conditions (such as asthma, diabetes, or heart disease), people with a body mass index (BMI) of 40 kg/m2 or higher, pregnant women, and children younger than 5 years, especially those younger than 2 years.
- **[9]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#002`): HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
ADDRESS patient questions and any concerns about influenza vaccines, including side effects, safety, and vaccine effectiveness in plain language. Acknowledge that while people who get an influenza vaccine may still get sick with, and spread influenza, there are studies that show that vaccination can make illness less severe, potentially preventing hospital stays or worse.
REMIND patients that influenza vaccines can help protect them and their loved ones from influenza illness and serious complications that can result from influenza, such as hospitalization or even death for some people. Remind them that even if they are not at higher risk of getting very sick from flu, people around them - babies, older people, people with weakened immune systems - may be at higher risk, so getting vaccinated can help protect the people around them.
EXPLAIN the potential costs of getting influenza, including potential serious health effects for the patient, time lost (such as missing work or family obligations), financial costs, and potentially spreading influenza to more vulnerable family or friends.

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 9. S17 pass 1: Likely to vaccinate, asked when: timing starts from today

**Request** (P-010): When should I contact this resident about the flu vaccine, and what should I say? Save a short plan.

**Answer.** Low priority but very likely to vaccinate (about 92%): the only barrier is that this resident needs a prompt, so a reminder plus an easy opportunity should be enough. Contact them within the next few days by their preferred channel (text, phone or letter) with a reminder that flu vaccination is due, since reminder and recall notices are effective at raising vaccination rates [1]. It is now past the ideal September–October window, so suggest getting vaccinated in the next week or two rather than waiting; vaccination should continue throughout the season as long as influenza viruses are circulating [2]. Keep the message short and practical, pointing to where they can get the vaccine [3].

**Talking points.**

- (needs_reminder) Send a short reminder now: "Flu vaccination is due for this season — it's not too late, and vaccination continues through the season as long as flu is circulating [2]."
- (needs_reminder) Make it convenient: name one or two nearby options — doctor's office, clinic, health department, pharmacy, urgent care, or workplace — since flu vaccines are offered in many places [3].

**Next steps.**

- Send a reminder within the next 2–3 days by the resident's preferred channel (text, phone call, or letter/postcard), as reminder and recall notices can be delivered by telephone, letter, postcard, or text [1].
- Include the name and address of one or two convenient vaccination locations near the resident [3].
- If there is no response after about a week, follow up with a second brief reminder [1].
- Log the reminder and any response in the outreach record so the resident can be recalled if they are not yet vaccinated.

**Cited passages.**

- **[1]** Increasing Appropriate Vaccination: Client Reminder and Recall Systems (`cpstf-client-reminders#000`): Increasing Appropriate Vaccination: Client Reminder and Recall Systems Intervention Definition Client reminder and recall interventions are used to remind members of a target population that vaccinations are due (reminders) or late (recall). Reminders and recalls differ in content and are delivered by various methods-telephone, letter, postcard, text messages, or other. Most reminder and recall notices are tailored for individual clients, and many are accompanied by educational messages about the importance of vaccination. Task Force Finding (May 2015) The Community Preventive Services Task Force recommends client reminder and recall interventions based on strong evidence of effectiveness in improving vaccination rates: (1) in children, adolescents and adults; (2) in a range of settings and populations; (3) when applied at different levels of scale-from individual practice settings to entire communities; (4) across a range of intervention characteristics (e.g., reminder or recall, content, theoretical basis and method of delivery); and (5) whether used alone or with additional components. Rationale Basis of Finding This Task Force finding is based on evidence from a Community Guide systematic review completed in 2008 (19 studies, search period 1997-2007) combined with more recent evidence (10 studies, search period 2007-2012).
- **[2]** Prevention and Control of Seasonal Influenza with Vaccines: Summary of Recommendations, 2025-26 (`cdc-acip-summary-2025-26#001`): - For most groups, vaccination should ideally be offered during September or October. Vaccination should continue throughout the season as long as influenza viruses are circulating.
- Timing considerations for specific groups include:
- For most adults (particularly those aged ≥65 years) and during the first or second trimester of pregnancy, vaccination during July and August should be avoided unless there is concern that later vaccination might not be possible.
- Children aged 6 months through 8 years who need 2 doses (Figure) should receive dose 1 as soon as vaccine is available.
- Vaccination during July and August can be considered f or children of any age who require only 1 dose, particularly if there is concern that later vaccination might not be possible.
- Vaccination in July and August can be considered during the third trimester of pregnancy.
- **[3]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#009`): Flu vaccines are offered in many doctor's offices and clinics. Even if you don't have a regular doctor or nurse, you can get a flu vaccine somewhere else like a health department, pharmacy, urgent care clinic, college health center, and even in some schools and workplaces.
Why you need flu vaccine every year:
A flu vaccine is needed every year for two reasons. First, a person's immune protection from vaccination declines over time, so an annual flu vaccine is needed for optimal protection. Second, because influenza viruses are constantly changing, the composition of flu vaccines is reviewed annually, and vaccines are updated to protect against the viruses that research indicates will be most common during the upcoming flu season. For the best protection, everyone 6 months and older should get vaccinated annually.
Protection after vaccination:
It takes about two weeks after vaccination for antibodies to develop in the body and provide protection against influenza virus infection. That's why it's best to get vaccinated before influenza viruses start to spread in your community.

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._

## 10. S18 pass 1: Correction in a second turn: the earlier follow-up is cancelled, not left open

**Request** (P-007): Sorry, it should be Nurse Tan, and on Wednesday instead.

**Answer.** Medium priority: this resident's likelihood of vaccinating is about 46%, so a conversation is worth having but expect real hesitation. The main barrier is a strong worry about getting sick from the vaccine ("very worried"), followed by no recommendation from a doctor and only partial confidence that the vaccine works ("somewhat effective"). Take the side-effect worry seriously and explain that the flu shot cannot give flu and that most side effects are mild and short-lived [1][2]. Because they are only partly convinced, build on what they already accept rather than arguing effectiveness. A clear recommendation from a health professional matters here, and since it is already mid-November, suggest getting vaccinated in the next week or two rather than waiting [3]. I cancelled the earlier follow-up task (Nurse Lee, Monday 23 November 2026) and created a new one: Nurse Tan, Wednesday 25 November 2026.

**Talking points.**

- (fears_side_effects) Acknowledge the worry first: the flu shot cannot give you flu because the viruses in it are killed (inactivated) [1]. Most people report no side effects at all, and when they do occur they are usually mild and go away on their own within a few days - soreness or swelling at the injection site, headache, fever, muscle aches, nausea, fatigue [4][5][2].
- (fears_side_effects) If they raise serious reactions: flu vaccines have a good safety record, with hundreds of millions of Americans safely vaccinated over the past 50 years [2]. The possible GBS association is estimated at fewer than 1 or 2 cases per one million people vaccinated, and GBS is more common after flu illness than after vaccination [4].
- (no_doctor_recommendation) Give a clear, strong recommendation yourself: a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated [6][7]. Offer to have their doctor or vaccination provider review it with them at the visit.
- (doubts_effectiveness) Build on their view that the vaccine is somewhat effective: it reduces the risk of flu and its potentially serious complications [7]. Keep it brief and don't push against a doubt they don't hold.
- (needs_reminder) Vaccination should continue after October and throughout the flu season while viruses are circulating and unexpired vaccine is available, so getting it now is still worthwhile [3]. Suggest booking a slot in the next week or two.

**Next steps.**

- Book the follow-up with Nurse Tan for Wednesday 2026-11-25.
- Before the visit, send a short message or note confirming the day and time and where the vaccination will take place.
- At the visit, have Nurse Tan give the recommendation directly and offer the vaccine at the same appointment if the resident is ready [8].
- If the resident wants more time, agree a check-in call about a week after the Wednesday visit.

**Cited passages.**

- **[1]** Key Facts About Seasonal Flu Vaccine (`cdc-flu-vaccine-key-facts#018`): While a flu vaccine cannot give you flu illness, there are different side effects that may be associated with getting a flu shot or a nasal spray flu vaccine. These side effects are usually mild and short-lasting, especially when compared to symptoms of flu.
A flu shot: The viruses in a flu shot are killed (inactivated), so you cannot get flu from a flu shot. Some minor side effects that may occur are:
- Soreness, redness, and/or swelling where the shot was given
- Headache
- Fever
- Muscle aches
- Nausea
- Fatigue
The nasal spray: The viruses in the nasal spray vaccine are weakened and do not cause flu illness. In children, side effects from the nasal spray may include:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
In adults, side effects from the nasal spray vaccine may include:
- Runny nose
- Headache
- Sore throat
- Cough
If these problems occur, they begin soon after vaccination and usually are mild and short-lived. A flu shot, like other injections, can occasionally cause fainting.
- **[2]** Flu Vaccine Safety (`cdc-flu-vaccine-safety-overview#000`): - Flu vaccines have a good safety record. Hundreds of millions of Americans have safely received flu vaccines over the past 50 years, and there has been extensive research supporting the safety of flu vaccines.
- Flu vaccines cannot cause flu.
- Side effects of the flu vaccine are generally mild and go away on their own within a few days.
Flu vaccine cannot cause flu:
The vaccines either contain inactivated virus, meaning the viruses are no longer infectious, or a particle designed to look like an influenza virus to your immune system. While the nasal spray flu vaccine does contain a live virus, the viruses are changed so that they cannot give you the flu.
- **[3]** Prevention and Control of Seasonal Influenza with Vaccines: Recommendations of the ACIP - United States, 2025-26 Influenza Season (MMWR 74(32)) (`cdc-acip-mmwr-2025-26#008`): For most persons who require only 1 dose of influenza vaccine for the season, vaccination should ideally be offered during September or October. However, vaccination should continue after October and throughout the influenza season as long as influenza viruses are circulating and unexpired vaccine is available. Vaccination during July and August is not recommended for most groups because of potential waning of vaccine-induced immunity during the influenza season ( 13-33), particularly among older adults (13,14,16,23,26,32). However, vaccination during July or August may be considered for any recipient if there is concern that later vaccination might not be possible. Considerations for timing of vaccination follow.
- Most adults (particularly those aged ≥65 years) and pregnant women in the first or second trimester. Vaccination during July and August should be avoided unless there is concern that vaccination later in the season might not be possible.
- **[4]** Flu Vaccine Safety (`cdc-flu-vaccine-safety-overview#001`): Like any medical product, vaccines can cause side effects. Side effects of the flu vaccine are generally mild and go away on their own within a few days.
Common side effects from the flu shot include:
- Soreness, redness, and/or swelling from the shot
- Headache
- Fever
- Nausea
- Muscle aches
The flu shot, like other injections, can occasionally cause fainting.
Some studies have found a possible small association of injectable flu vaccine with Guillain-Barré syndrome (GBS). Overall, these studies estimated the risk for GBS after vaccination as fewer than 1 or 2 cases of GBS per one million people vaccinated. Other studies have not found any association. GBS also, rarely, occurs after flu illness. Even though GBS following flu illness is rare, GBS is more common following flu illness than following flu vaccination. GBS has not been associated with the nasal spray vaccine.
- **[5]** Influenza (Flu) Vaccine Safety (`cdc-flu-vaccine-safety#003`): CDC recommends annual flu vaccination for everyone ages 6 months and older with any flu vaccine licensed by FDA that is appropriate for the recipient's age and health status. Vaccination is particularly important for people who are at high risk of developing serious complications from the flu. See information for:
- People who can get the flu vaccine
- People who should not get a flu vaccine
- People who should talk to their healthcare provider before getting a flu vaccine
Common side effects:
Vaccines, like any medical product, can have side effects. Many people who get an annual flu vaccine report no side effects at all. Most side effects reported after flu vaccination are mild and disappear on their own in a few days without treatment.
Injectables (inactivated influenza vaccine [IIV] and recombinant influenza vaccine [RIV]):
- Injection site reactions that include soreness, redness, and swelling at the injection site
- Fever
- Muscle Aches
- Headache
- Fatigue
In children:
- Runny nose
- Wheezing
- Headache
- Vomiting
- Muscle aches
- Fever (low grade)
- **[6]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#000`): - The decision to get a flu vaccine, or any vaccine, is a personal one. Informed consent is critical to making the health care decisions that are right for each patient. Research shows that a strong recommendation from a healthcare professional is an important factor in whether someone decides to get vaccinated. Past research also has shown that most adults believe influenza vaccination is important, but they need a reminder to get vaccinated. CDC recommends flu vaccination for everyone 6 months and older with rare exception. As their healthcare provider, you are best equipped to give your patients vaccination advice based on their specific circumstances.
- Healthcare professionals can use these tips in conversations with patients about vaccinations.
- **[7]** Talking About Influenza Vaccination (making a strong vaccine recommendation) (`cdc-hcp-strong-recommendation#001`): It is important that all patients be informed about the benefits, side effects, and more serious, rare adverse events that can happen after influenza vaccination. As a healthcare provider, you are best positioned to recommend what is best for your patient; however, CDC research has shown that a strong recommendation in favor of vaccination is an important factor in whether or not someone gets vaccinated. CDC suggests using the SHARE approach to help patients make informed decisions about vaccinations:
SHARE the reasons why an influenza vaccine may be beneficial, including the fact that it can reduce the risk of influenza and its potentially serious complications. This could be especially important for certain patients, depending on their age, health status, lifestyle, occupation, or other risk factors.
HIGHLIGHT your experiences with influenza vaccines (personal or in your practice), as appropriate, to reinforce the benefits and encourage influenza vaccination if that is in your patients' best interest.
- **[8]** Adult Immunization Standards (`cdc-adult-immunization-standards#002`): 2. Make clear recommendations for vaccines that patients need. For some patients, a recommendation may not be enough. Share important information to help patients make informed decisions about vaccinations:
- Remind patients that vaccines protect them and their loved ones against a number of common and serious diseases.
- Explain the potential costs of getting sick, including serious health effects, time lost (such as missing work or family obligations), and financial costs.
3. Administer vaccines or refer your patients to a vaccination provider.
- Recommend and offer vaccines at the same visit. Research shows that when patients receive a vaccine recommendation and are offered the vaccine at the same time, they are more likely to be vaccinated.
- Implement standing orders or protocols.Ensure patients' vaccine needs are routinely reviewed, and patients get reminders about vaccines they need.
- Refer patients to providers in the area that offer vaccines that you don't stock. Vaccines may be available at private doctor offices, pharmacies, workplaces, community health clinics, health departments or other community locations, such as schools and religious centers.
4. Document vaccines received by your patients in their medical records and in immunization information systems (IIS).

Second-provider judge: share of supported sentences 1.0; unsupported: none.

_The rating is in the table at the top._
