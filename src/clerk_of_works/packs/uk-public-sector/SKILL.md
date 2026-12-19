---
name: uk-public-sector
description: UK public sector duties for code and services - accessibility (WCAG 2.2 AA), cookies and consent, Secure by Design, algorithmic transparency, data protection. Load when building user-facing pages, handling personal data, adding analytics, making automated decisions about people, or preparing for a service assessment.
---

# UK public sector standards

Which duties apply depends on the organisation. If you are not sure whether the
team is central government, an arm's-length body (ALB) or wider public sector,
ask the user rather than guess.

| Standard                                                                                                                                                              | Applies to                                                          | What it means for code                                                           |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| [Public Sector Bodies Accessibility Regulations 2018](https://www.gov.uk/guidance/accessibility-requirements-for-public-sector-websites-and-apps)                     | All public sector bodies, unless exempt. Legal duty                 | Websites and apps meet WCAG 2.2 AA, with an accessibility statement              |
| [Secure by Design](https://www.security.gov.uk/policy-and-guidance/secure-by-design/)                                                                                 | Mandatory for central government and ALBs; optional elsewhere       | Risk-driven security from the start, throughout the life cycle                   |
| [Algorithmic Transparency Recording Standard](https://www.gov.uk/government/collections/algorithmic-transparency-recording-standard-hub)                              | Mandatory for departments and in-scope ALBs; encouraged elsewhere   | Publish a record for algorithmic tools that support decisions about people       |
| [Service Standard](https://www.gov.uk/service-manual/service-standard) and [Technology Code of Practice](https://www.gov.uk/guidance/the-technology-code-of-practice) | Services and spend assessed by central government                   | User needs, open code, open standards, security, reuse                           |
| [Software Security Code of Practice](https://www.gov.uk/government/publications/software-security-code-of-practice)                                                   | Voluntary for software vendors; a useful bar for in-house teams too | Secure development, build environment, deployment and maintenance, communication |
| UK GDPR, Data Protection Act 2018 and PECR                                                                                                                            | Everyone                                                            | Data minimisation, lawful basis, consent for non-essential cookies               |

## When writing code

### Accessibility

- Use the GOV.UK Design System (or your organisation's) components rather than custom ones: they are tested against WCAG 2.2.
- Every form field has a visible label. Errors appear in an error summary and next to the field.
- Images have alt text (`alt=""` if decorative). Pages set `lang`. Never use a positive `tabindex`.
- Do not rely on colour alone. Everything works with a keyboard alone.
- Automated tools find only part of the problems: say when manual and assistive technology testing are still needed.

### Security (Secure by Design)

- Name the risks a change affects and the control that addresses each. Ask for a threat model if there is none.
- Least privilege for service accounts and tokens. No secrets in code. Encrypt data in transit (`https://`).
- Validate input on the server. Log security events, never personal data or secrets.
- Check new dependencies with `clerk deps`.

### Personal data

- Collect only what the service needs. Ask the user what the retention period is if it is not written down.
- Keep personal data out of logs, analytics, error messages and test fixtures. Use made-up data.
- If a change starts processing a new kind of personal data, tell the user a data protection impact assessment may be needed.

### Cookies and analytics

- Load analytics only after the user accepts analytics cookies. Essential cookies need no consent but must be listed on the cookies page.

### Algorithms that affect people

- If code scores, ranks, filters or decides about people (eligibility, risk, prioritisation), tell the user it may need an ATRS record and human review. Do not hide that logic in configuration.

### Open by default

- Write code as if it will be published, because the Technology Code of Practice expects code in the open unless there is a good reason not to.

Record significant decisions with `clerk decide`.
