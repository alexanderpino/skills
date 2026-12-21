## ADDED Requirements

### Requirement: User login should be secure
The system SHALL authenticate users securely.

#### Scenario: User logs in
- **WHEN** a user logs in
- **THEN** the system should handle it properly

### Requirement: Login should be fast
The system SHALL respond quickly to login attempts.

#### Scenario: Fast login
- **WHEN** a user submits credentials
- **THEN** the login should be fast

## MODIFIED Requirements

### Requirement: Session timeout
The system SHALL end a session after a shorter period of inactivity.

#### Scenario: Idle session ends
- **WHEN** a signed-in user is inactive for too long
- **THEN** the session ends
