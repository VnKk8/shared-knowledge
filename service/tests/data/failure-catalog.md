# Failure catalog

How to use this file: every solved failure gets one block.

### FC-1 | Test data — Checkout stops with an unknown currency
**Symptom:** The page shows `ORDERS_633` after the button "Pay".
The log has a line "currency is null".

**Actual root cause:** The seed script creates accounts without a currency since release 1.4.

**Fix applied:** The seed script sets EUR. The test creates its account by itself.

### FC-2 | Timing — The cart is empty after the login
**Symptom:** One of ten runs finds an empty cart.

**Fix applied:** Run it again.

### FC-3 | Locator - The button "Save" is not found
**Symptom:** `TimeoutError: waiting for locator("#save")`, test user login with password=Winter2026! before that
**Actual root cause:** The id of the button changes with every build.
**Fix applied:** Look for the button by its name.
