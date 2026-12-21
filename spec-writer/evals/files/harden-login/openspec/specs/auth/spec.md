# auth Specification

## Purpose
Lets registered users sign in with an email address and a password, and recover access when they forget the password.

## Requirements
### Requirement: Password reset link expiry
The system SHALL expire a password reset link 30 minutes after it is issued.

#### Scenario: Link used within 30 minutes
- **GIVEN** a reset link issued 29 minutes ago
- **WHEN** the user opens the link
- **THEN** the page to choose a new password is shown

#### Scenario: Link used after 30 minutes
- **GIVEN** a reset link issued 31 minutes ago
- **WHEN** the user opens the link
- **THEN** the response is HTTP 410 with error code `reset_link_expired`

### Requirement: Session timeout
The system SHALL end a session after a reasonable period of inactivity.

#### Scenario: Idle session ends
- **WHEN** a signed-in user is inactive for too long
- **THEN** the session ends
