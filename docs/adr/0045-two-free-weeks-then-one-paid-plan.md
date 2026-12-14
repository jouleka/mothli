# ADR 0045 — One paid plan for the reading companion

Reading remains free. A reader needs a plan from their first companion question, as decided in
[ADR 0046](0046-no-free-weeks.md). This replaces the original trial and web checkout design.
The [original decision and implementation notes](https://github.com/jouleka/mothli/blob/8404e6faf0d10b024dfdd0ac324126396455255d/docs/adr/0045-two-free-weeks-then-one-paid-plan.md) remain in Git history.

## Access

The account owns access across web, iOS and Android. A gift can also grant access.
[ADR 0058](0058-one-plan-bought-on-the-web-or-in-the-apps.md) describes how the server
resolves overlapping plans, store verification and grace periods. Migration 0057 updates
the web provider. All platforms use the same plan state and the same reader limits.

## Web purchases

Polar hosts checkout and handles recurring payments. Mothli creates a checkout for the
signed-in account, stores the checkout ID and a digest of a one-use token, and reuses an
open checkout when the reader changes the billing interval. An active store plan or a
renewing store subscription in payment retry blocks a new web checkout.

A redirect never grants access. Signed subscription events identify the product and
account. For a new subscription, Mothli must match the checkout token to that account.
If the first event is late, a plan refresh from any device can retrieve the checkout and
subscription directly from Polar. The hourly check reconciles known subscriptions.
Repeated and out-of-order events cannot undo a newer subscription update.

## Management

Readers manage a subscription where they bought it. Web checkout, cancellation, resuming
renewal and the customer portal require the web session and CSRF protection. Mobile
sessions receive the plan status without web purchase or management actions.

Canceling renewal leaves access until the paid period ends. A full refund ends that
subscription's access and triggers cancellation. Deleting a Mothli account schedules
cancellation of its web subscription. The server retries pending cancellations and holds
erasure if renewal is still possible. Readers cancel native subscriptions in the store.

See the [hosted runbook](../runbooks/hosted-deployment.md) for configuration, verification,
backup, reconciliation and deletion procedures.
