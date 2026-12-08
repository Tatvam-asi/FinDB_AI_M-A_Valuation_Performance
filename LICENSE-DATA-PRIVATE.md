# OpinioBench Evaluation Licence 1.0 (validation and test splits)

SPDX-License-Identifier: LicenseRef-OpinioBench-Evaluation-1.0

Copyright © 2026 Devesh Kumar. All rights reserved except as granted below.

The code is licensed under Apache-2.0 (`LICENSE`) and the public split under CC BY 4.0
(`LICENSE-DATA-PUBLIC.md`). The held-out validation and test splits are not published. They
are made available free of charge, on request, only under this licence.

**1. Agreement and acceptance.**

1.1 This licence is an agreement between Devesh Kumar ("Licensor") and the Licensee (clause
1.3). The Licensor does not publish the Data. He makes it available only to people who accept
this licence, and in exchange for that access the Licensee makes the promises in this licence.

1.2 You accept this licence by writing "I have read and agree to the OpinioBench Evaluation
Licence 1.0" in a request for access to the Data (for example, the access request on the
restricted Zenodo record), or by signing it or clicking to accept it. Your typed statement is
your electronic signature. If you do not agree, do not request, download or use the Data.

1.3 "Licensee" means the person who accepts. If you accept for an organisation, such as your
employer or university, you confirm that you are authorised to bind it, and the organisation is
also the Licensee. Otherwise you accept for yourself only, and you may not use the Data for an
organisation's work until the organisation has accepted this licence in writing (an email from
a person authorised to bind it is enough). You confirm that you are at least 18 years old.

**2. The Data.**

2.1 "Data" means the files of the OpinioBench version 0.2.0 validation and test splits that the
Licensor makes available under this licence (`opiniobench_validation.jsonl`,
`opiniobench_test.jsonl` and `private_manifest.json`), including their questions, stated
inputs, options, reference answers, tolerances and evidence, and any copy, subset, extract or
adaptation of them. A set of questions or answers rebuilt from the Data, or rebuilt by running
the OpinioBench code to reproduce the held-out splits, is an adaptation of the Data.

2.2 The Data does not include the public split, the code or the documentation, which are
licensed under CC BY 4.0 and Apache-2.0.

2.3 This licence covers version 0.2.0 only. A later version is not licensed under it, even if
it becomes available through the same Zenodo record or access grant; using a later version
requires accepting the terms the Licensor states for that version.

**3. Licence.** Subject to this licence, the Licensor grants the Licensee a worldwide,
non-exclusive, non-transferable, non-sublicensable, royalty-free licence to use the Data to
evaluate AI models and systems, for research, teaching, journalism and internal evaluation,
including internal evaluation by commercial organisations. The validation split may be used to
develop and tune a system; the test split may be used only to measure a finished system. The
licence lasts as long as the Licensee complies with it, unless it ends under clause 13.

**4. What the Licensee may publish.**

4.1 The Licensee may publish evaluation results: scores, confidence intervals, breakdowns by
family, track, difficulty or error category, costs, and its own analysis of them.

4.2 The Licensee may not publish any question, stated input, option, reference answer or
evidence quote from the Data, or a model's answer to a task in the Data. Examples in a
publication must come from the public split.

4.3 For replication, the Licensee may publish its code, prompts and aggregate results, and
should state that the Data is available from the Licensor on request under this licence. It may
not deposit or share the Data itself.

4.4 Every publication must give the citation in clause 7.

**5. What the Licensee may not do.** The Licensee will not, and will not let anyone else:

(1) publish, share, sell, lend or otherwise make available the Data, or any part of it, except
as clauses 4 and 6 allow;

(2) offer to others a benchmark, dataset, API, evaluation service or other product or service
that contains the Data, or that is built from the Data and could be used in place of it;

(3) use the Data, or anything derived from it, for AI Training. "AI Training" means training,
fine-tuning, distilling or reinforcement-learning a language model, a generative AI model, or
any other machine-learning model that takes text or documents as input, or creating data for any
of those purposes (for example question-and-answer pairs, synthetic examples or reward signals).
It does not include evaluating a model by comparing its outputs with the Data, as long as
neither the reference answers nor anything derived from them are given to the model or used to
improve it;

(4) use the test split to select, tune or train a system, or run it on a system repeatedly to
search for a better score;

(5) give the Data, or any substantial part of it, to an AI model or online service whose
provider may use it to train models (for example a consumer AI chat service with model training
switched on). Running a model on the Data through a service whose terms bar training on the
inputs is allowed;

(6) remove the canary string, `NOTICE` or licence markings from any copy;

(7) share a Zenodo access link or login that gives access to the Data; or

(8) state or imply that the Licensor, the SEC, CFA Institute, any model provider or any company
or adviser named in the Data endorses the Licensee or its work.

**6. Team access.** The Licensee may let its own employees and students, and co-authors who have
agreed in writing (an email is enough) to be bound by this licence, use the Data for the
Licensee's project. The Licensee is responsible for their compliance.

**7. Citation.** Every publication, report, presentation, product or leaderboard that uses the
Data, or results derived from it, must cite OpinioBench as given in `CITATION.cff`, including
the DOI of the record from which the Licensee received the Data.

**8. Confidentiality and security.** The Data is confidential information of the Licensor until
he publishes it openly. The Licensee will keep the Data secure, with at least the care it uses for
its own confidential research data, will tell the Licensor promptly if it learns of any access to
or use of the Data that this licence does not allow, and will confirm in writing on reasonable
request that it is complying with this licence. This clause does not apply to information that is
or becomes public other than through a breach of this licence, or that the Licensee obtains from
the filings or other sources without using the Data.

**9. Third-party material and facts.** Quotes from SEC filings remain the material of their
authors; this licence grants no rights in them. This licence does not restrict the Licensee's use
of facts that it obtains from the filings or other sources without using the Data.

**10. Corrections and feedback.** The Licensor may publish corrections to the Data. The Licensor
may use any error report, correction or suggestion the Licensee gives him, for any purpose and
without obligation.

**11. No warranty.** THE DATA IS PROVIDED "AS IS" AND "AS AVAILABLE", WITH ALL FAULTS. TO THE
FULLEST EXTENT THE LAW ALLOWS, THE LICENSOR DISCLAIMS ALL WARRANTIES, EXPRESS OR IMPLIED,
INCLUDING ANY WARRANTY OF ACCURACY, COMPLETENESS, MERCHANTABILITY, FITNESS FOR A PARTICULAR
PURPOSE, TITLE OR NON-INFRINGEMENT. The Data was compiled on a best-efforts basis and may contain
errors, omissions and missed values, and the Licensee bears all responsibility for its use. Its
reference answers come from DealAssumptions values, and a sample of tasks was checked in an
independent automated review, which a person has not checked (see `docs/DATASHEET.md`). The Data
is not investment, legal, tax or accounting advice, and it is not a fairness opinion or valuation.

**12. Limitation of liability.** TO THE FULLEST EXTENT THE LAW ALLOWS, (A) THE LICENSOR IS NOT
LIABLE FOR ANY INDIRECT, INCIDENTAL, SPECIAL, CONSEQUENTIAL, EXEMPLARY OR PUNITIVE DAMAGES, OR FOR
LOST PROFITS, TRADING OR INVESTMENT LOSSES OR LOST DATA, ARISING FROM THE DATA OR THIS LICENCE;
AND (B) THE LICENSOR'S TOTAL LIABILITY ARISING FROM THE DATA OR THIS LICENCE IS LIMITED TO
US$100. THESE LIMITS APPLY WHATEVER THE LEGAL THEORY, BUT DO NOT LIMIT LIABILITY THAT THE LAW
DOES NOT ALLOW TO BE LIMITED, SUCH AS LIABILITY FOR FRAUD, GROSS NEGLIGENCE OR WILFUL MISCONDUCT.

**13. Termination.**

13.1 The Licensee may end this licence at any time by deleting the Data and telling the
Licensor.

13.2 This licence ends automatically, without notice, if the Licensee breaches clause 5(1), 5(2),
5(3), 5(4), 5(5) or 8. It also ends if the Licensee breaches any other term and does not cure
the breach within 30 days after notice from the Licensor.

13.3 The Licensor may end this licence, or require the Licensee to delete specific material, by
notice if he reasonably decides that this is needed to comply with the law or to resolve a
third-party claim about the Data.

13.4 When this licence ends, the Licensee will stop using the Data, delete every copy (including
copies held by its team under clause 6), and on request confirm in writing that it has done so.
Copies in routine backups may be kept until they are overwritten in the ordinary course, as long
as nobody uses them.

13.5 Results already published in accordance with clause 4 may stay published. Clauses 5, 7, 8,
9, 11, 12, 13.4, 13.5, 14, 15 and 16 survive the end of this licence. The Licensor may withdraw
the Licensee's access on Zenodo when this licence ends.

**14. Remedies.** A breach of clause 5 or 8 may cause the Licensor harm that money cannot
adequately repair, for example contamination of the held-out splits. The Licensor may ask a
court for an injunction or for specific performance, in addition to any other remedy. If the
Licensee uses the Data in a way this licence does not allow, the Licensee will also pay the
Licensor, on request, a reasonable licence fee for that use, measured by the Licensor's list price
for a licence covering that use where one exists.

**15. Law and courts.** This licence is governed by the laws of the State of Wyoming, USA, and
applicable US federal law, without regard to conflict-of-laws rules. The state and federal courts
located in Laramie County, Wyoming have exclusive jurisdiction over any dispute arising from or
relating to this licence or the Data, and the Licensor and the Licensee consent to their
jurisdiction. The Licensor may, however, seek an injunction or other urgent relief in any court
that has jurisdiction. This clause does not take away any protection that a consumer has under
the law of the country where they live and that cannot be excluded by agreement.

**16. General.**

16.1 Entire agreement. This licence is the whole agreement about the Data. If a summary of it
(in a README, a record description, `NOTICE` or elsewhere) differs from it, this licence prevails.

16.2 Assignment. The Licensee may not assign or transfer this licence. The Licensor may assign it,
in whole or in part, including to a company that he controls or to a successor to the
OpinioBench project; a notice on the Zenodo record is enough notice of an assignment.

16.3 Severability. If a court finds part of this licence unenforceable, that part is to be
enforced to the extent allowed and the rest stays in effect.

16.4 No waiver. Not enforcing a term, or delay in enforcing it, does not waive it.

16.5 Later versions and terms. The Licensor may offer later versions of the Data, or this version
to new licensees, on different terms, including for a fee. A licence already granted keeps its
terms unless the Licensee agrees in writing to new ones.

16.6 Notices. Notices are given in the Zenodo request thread or by email: to the Licensee at the
address used for its request, and to the Licensor at the contact address stated on the restricted
Zenodo record. A notice is given when sent.

16.7 No obligation. The Licensor need not grant any request, give support or updates, or keep the
Data available.

16.8 Privacy. The Licensor handles the personal information in access requests as described in
the privacy notice on the restricted Zenodo record.

**17. Contact.** Request access with the "Request access" button on the restricted Zenodo record
of the OpinioBench held-out splits, https://doi.org/10.5281/zenodo.24914657 (linked from the
open OpinioBench record as "Is supplemented by"). Contact address: dk3215@nyu.edu.
