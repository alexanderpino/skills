## Feature: Order changes

Customers can change or cancel orders after placing them.

### Rule: Cancellation window

```gherkin
Scenario: Cancel a fresh order
  Given an order placed 2 hours ago
  When the customer cancels it
  Then the order status shown is "cancelled"
```

Orders MUST be cancellable within 24 hours of placement and MUST NOT be cancellable after that.

### Rule: Volume discount

```gherkin
Scenario: Small order
  Given a cart with fewer than 10 items
  When the customer checks out
  Then no volume discount is applied

Scenario: Large order
  Given a cart with more than 10 items
  When the customer checks out
  Then a 5% volume discount is applied
```

### Rule: Late cancellation

```gherkin
Scenario: Cancel within two days
  Given an order placed 40 hours ago that has not shipped
  When the customer cancels it
  Then the order status shown is "cancelled"
```

The system SHALL allow cancellation up to 48 hours after placement.

### Rule: Order confirmation

```gherkin
Scenario: Confirmation email after placing an order
  Given a customer with a verified email address
  When the customer places an order
  Then the customer receives a confirmation email within 5 minutes
  And the email shows the order number and the order total
```
