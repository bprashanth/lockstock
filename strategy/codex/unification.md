# Can a folder do the job of an NGO application?

28 December 2026 · Paper assessment and proposed test. [Course](course.md) · [Services and exceptions](services.md)

**Provisional answer.** Teach one way to build reviewable records and publish from them. A small team can run substantial parts of a management system this way. When the job includes sending a campaign or enforcing a decision at the moment someone saves a record, keep a service responsible for that action.

The most promising test is to take **one programme through four departments**. If each room has to read the same transcript again or rebuild everyone else's database, the pattern has failed even if all four dashboards look great.

## What exactly gets minified?

Start from a user's verb and the smallest decision that would make next week easier. Separately, start from the software. Read its forms, validation code, reports and tests. Look for a rule the user forgot to mention. Meet in the middle with a working example and a case that must fail.

| Witness role | What survives from the product | What can be skipped |
|---|---|---|
| Journalist | An observation with source, author, time, stable subject ID and evidence link | Transcription when a form or CSV already exists |
| Clerk | Typed rows, vocabulary, reference checks and a list of uncertain matches | An LLM when exact filters suffice |
| Historian | A dated reconstruction from accepted rows, corrections, cancellations and late arrivals | Persistent mutable state for a one-off report |
| Judge | A named person decides contested claims and approves a particular version for a particular audience | Repeated manual approval of routine internal calculations under an agreed rule |
| Mini | A view, export or draft with cutoff, evidence references and audience | HTML if the best output is a marked-up workbook or a CSV |
| Connected service, when needed | A validated action and a receipt that becomes new evidence | A permanent server for a manually delivered report |

The roster or grant agreement supplies **what should have happened**. Compare it with what happened by rule. An auditor can be a simple check in the Clerk or Historian. Avoid a mandatory extra agent.

## From a paid product to a teachable job

These are functional comparisons, not claims of feature parity. Links lead to product documentation or source. “Folder” means the stated job ends with an independently usable artefact. “Connected” means success depends on another system accepting or performing work.

| Work people bring | Commercial reference → open-source reference | Smallest useful mini | Boundary |
|---|---|---|---|
| Marketing · plan and repurpose stories | [Buffer](https://support.buffer.com/articles/scheduling-posts-4Qdld7giAZ) → [Postiz](https://github.com/gitroomhq/postiz-app) | Asset register + permissions + prior posts → calendar, LinkedIn copy, Instagram preview and channel-specific export | **Folder** for editorial work. **Connected** for account tokens, scheduled posting, resulting URLs and analytics. [Some Instagram steps](https://support.buffer.com/en-us/articles/using-instagram-with-buffer-YSjg2dXFV8) may need a person. |
| Marketing · send a newsletter | [Mailchimp](https://mailchimp.com/help/find-unsubscribe-link-audience/) → [listmonk](https://listmonk.app/docs/concepts/) | Story bank + audience criteria → proof, segment proposal and test message | **Connected** for sending. Check live subscriptions and suppressions in listmonk at dispatch. A stale exported audience is unsafe. |
| Outreach · run a WhatsApp campaign | [WATI](https://www.wati.io/en/blog/whatsapp-bulk-messages/) → [Whatomate](https://github.com/shridarpatil/whatomate) | Approved message template + roster → language variants, missing fields and follow-up list | **Connected** for delivery, replies, retries and agent assignment. Feed outcomes back into the next review. |
| Programmes · review a workplan | [Asana](https://help.asana.com/s/article/plan-and-execute-projects-with-timeline) → [ERPNext Projects](https://docs.frappe.io/erpnext/project-template) | Plan + minutes + completion evidence → missed milestones, dependencies and next owners | **Folder** for weekly review. Use an active service for automatic reassignment or time-critical reminders. |
| Field · track repeat visits | [CommCare hosted plans](https://commcare.dimagi.com/pricing/) → [ODK Entities](https://docs.getodk.org/entities-intro/) or [Frappe Changemakers](https://github.com/frappe/changemakers) | Roster + dated observations → per-site history and uncovered sites | **Folder** for reconciliation. Keep offline form distribution, identity resolution and authoritative case updates in the field system where required. |
| M&E · report indicators | [ActivityInfo](https://www.activityinfo.org/blog/posts/2025-09-09-guide-to-creating-an-indicator-tracking-table.html) → [DHIS2](https://docs.dhis2.org/en/implement/data-quality/data-entry.html) | Definitions + targets + period extracts → reproducible numerator, denominator, exceptions and revisions | **Folder** for a reporting cycle. Keep controlled submission, locking and multi-site permissions in a service. |
| Fundraising · cultivate leads | [Zoho CRM](https://help.zoho.com/portal/en/kb/crm/crm-reference/product-architecture-and-reliability/articles/zoho-crm-s-core-data-model-and-how-you-extend-it-safely) → [Frappe CRM](https://docs.frappe.io/crm/deal) or [CiviCRM Pelf](https://docs.civicrm.org/pelf/en/latest/) | Contacts + approved correspondence → opportunity stage, reasons, next contact and owner | **Folder** for preparation and handover. Use an authority for shared assignments and automatic writes. Zoho here means CRM only. |
| Fundraising · manage received grants | Donor pipeline plus internal finance → [Idlistack FMS](https://idlistack.com/apps/fms) | Grant + tranche + expense exports → due reports, receipts and utilisation by period | **Folder** for review. Preserve FMS for accepting changes and protecting linked records. |
| Grantmaker · award grants | [Fluxx Grantmaker](https://www.fluxx.io/products/grantmaker-fluxx-grants-management-software) → [Navari GMS](https://github.com/navariltd/navari_gms) | Applications + eligible review notes → completeness checks and a private decision brief | **Connected** for applicant access, reviewer separation, binding awards and disbursements. Distinct from raising money. |

A local social mini can be useful even with manual posting. Export the final asset, caption and accessibility text together. A staffer posts and records the URL. Add Postiz when scheduling matters. [Idlistack already offers listmonk](https://idlistack.com/apps/listmonk) and [Whatomate](https://www.idlistack.com/apps/whatomate). Those become natural destinations for work created in class.

## The Frappe test, using actual source

Frappe offers more than forms. A DocType maps naturally to a table and links to stable IDs. [Controller rules](https://docs.frappe.io/framework/user/en/basics/doctypes/controllers) can supply checks. A report becomes a saved query and mini. [Field permissions](https://docs.frappe.io/framework/user/en/basics/users-and-permissions) and [background jobs](https://docs.frappe.io/framework/user/en/api/background_jobs) require an enforcement point and a running worker respectively. Low concurrency does not remove those obligations.

I inspected [T4GC FMS at 46ebc7c](https://github.com/T4GC-Official/funder_management_system/tree/46ebc7cb448d6b1b5d3c545143a9487b7f5a2c7e) and [Changemakers at 2165230](https://github.com/frappe/changemakers/tree/2165230d01c852f90f758afbc136525d71f3e4b0). This is a source reading. Neither deployment was run or compared with production.

| Source behaviour | Folder equivalent | Challenge for the tutor |
|---|---|---|
| [FMS lead conversion][lead] checks for an existing donor and handles renewal | Propose a match with evidence. One reviewer confirms identity. | Replay an already converted lead and a new lead for the same organisation. No duplicate donor. |
| [Grant agreement][grant] derives dates, tranche status, received totals and checks the grant ceiling | Apply deterministic rules to a dated schedule. Preserve manual financial-year choices when dates are unchanged. | A tranche due 31 March arrives 2 April. Show pending at the first cutoff and delayed receipt in the next year. A schedule exceeding the grant must be flagged. |
| [Expense Item][expense] recomputes tranche expenditure from submitted items | Group submitted expense IDs by grant and tranche on a dated snapshot. [Budget vs utilisation][report] becomes a mini. | Submit ₹20,000, cancel it and submit a ₹17,000 amendment. Replaying the batch must still yield ₹17,000. |
| [Utilisation record][util] checks submitted budget lines and protects links to recorded expenses | Preflight proposed imports against the correct year, plan and line. Flag attempted deletions. | Offline advice cannot prevent another client saving an invalid change. FMS keeps authority. |
| [Changemakers visits][visit] link dated observations to a beneficiary. [Shelter exits][exit] check for a prior exit before insertion. | Reconstruct a timeline and flag competing exits. | Two offline workers record an exit for one admission. A review can expose the dispute. A live intake service must decide which exit to accept. |

**The interesting discovery** is that FMS already rebuilds a key total from underlying records. The folder approach shares that design. Start with a read-only FMS companion. Require parity on dated outputs before considering replacement of even one write operation.

## How tutors should test generalisation

1. Pick four jobs from the table. Use story clearance, visit coverage, indicator revision and grant utilisation. Include campaign dispatch as a deliberate counterexample.
2. For each job, one tutor starts with the NGO's workbook and interview. A second starts with the OSS repository, extracting fields, rules, reports and exceptions using synthetic data. Give both the same time and desired output. Keep the real next batch hidden.
3. Produce the same five things per job — an example input, a plain-language rule, a checked table with source references, one mini and an acceptance test. A frontier builder may draft rules on public source and synthetic fixtures. Exact amounts and eligibility checks run in code.
4. Replay with a duplicate, a late correction, a disputed identity and a change in audience permission. Shuffle the arrival order. Rebuild from scratch. A second team changes one definition without the author. Compare against the product or an independently checked answer key.
5. Record build and adaptation minutes, unsupported claims, incorrect totals, accidental disclosures, external actions and required services. The repository route earns its place if it saves work or catches consequential exceptions the workbook route missed.

**Proposed teaching decision.** Teach a common core if three of four teams can reuse the same folder and review process with only their rules, source mapping and output changed. Each passing job must reproduce its checked result for both periods, preserve disputes, avoid unauthorised output and survive an independent rerun. Teach a failed job separately. If each needs bespoke state machinery, retain Witness as a meeting exercise. If the workbook route wins, teach from the workbook and use OSS as a checklist.

[lead]: https://github.com/T4GC-Official/funder_management_system/blob/46ebc7cb448d6b1b5d3c545143a9487b7f5a2c7e/funder_management_system/donor_acquisition_management/doctype/organisation_lead/organisation_lead.py
[grant]: https://github.com/T4GC-Official/funder_management_system/blob/46ebc7cb448d6b1b5d3c545143a9487b7f5a2c7e/funder_management_system/engagement_module/doctype/grant_agreement/grant_agreement.py
[expense]: https://github.com/T4GC-Official/funder_management_system/blob/46ebc7cb448d6b1b5d3c545143a9487b7f5a2c7e/funder_management_system/utilisation_module/doctype/expense_item/expense_item.py
[util]: https://github.com/T4GC-Official/funder_management_system/blob/46ebc7cb448d6b1b5d3c545143a9487b7f5a2c7e/funder_management_system/utilisation_module/doctype/utilisation_record/utilisation_record.py
[report]: https://github.com/T4GC-Official/funder_management_system/blob/46ebc7cb448d6b1b5d3c545143a9487b7f5a2c7e/funder_management_system/utilisation_module/report/budget_vs_utilisation_report/budget_vs_utilisation_report.py
[visit]: https://github.com/frappe/changemakers/blob/2165230d01c852f90f758afbc136525d71f3e4b0/changemakers/frappe_changemakers/doctype/daily_visit_update/daily_visit_update.json
[exit]: https://github.com/frappe/changemakers/blob/2165230d01c852f90f758afbc136525d71f3e4b0/changemakers/frappe_changemakers/doctype/shelter_home_exit_record/shelter_home_exit_record.py
