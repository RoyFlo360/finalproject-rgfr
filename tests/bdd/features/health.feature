@smoke
Feature: Service health probes
  As an operator
  I want liveness and readiness probes
  So that the container stack can tell if the API is up and able to serve requests

  Scenario: Liveness does not touch any dependency
    Given the API is running
    When I request the liveness probe
    Then the response status is 200
    And the health body reports status "healthy" and environment "development"

  Scenario: Readiness is 200 when database and redis answer
    Given the API is running with healthy dependencies
    When I request the readiness probe
    Then the response status is 200
    And the readiness body reports status "ready"

  Scenario: Readiness is 503 when the database is down
    Given the API is running with a failing database probe
    When I request the readiness probe
    Then the response status is 503
    And the readiness body reports database as not ok

  Scenario: Readiness is 503 when redis is down
    Given the API is running with a failing redis probe
    When I request the readiness probe
    Then the response status is 503
    And the readiness body reports redis as not ok
