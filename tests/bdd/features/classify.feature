@smoke
Feature: Grounded product classification suggestions
  As a customs reviewer
  I want the API to suggest a tariff classification with citations and a confidence band
  So that I can review the suggestion before deciding

  Scenario: Answered consult returns a grounded suggestion
    Given the classification API is running with confident evidence
    When I classify "leche en polvo descremada para importar a México"
    Then the classify response status is 200
    And the classification status is "answered" with a citation and a confidence band

  Scenario: Short query is refused with query_too_short
    Given the classification API is running with confident evidence
    When I classify a padded query whose visible length is 9
    Then the classify response status is 422
    And the error code is "query_too_short" with min_chars 10

  Scenario: Off-topic request is refused with out_of_scope
    Given the classification API is running with confident evidence
    When I classify "dame la receta de la tarta de manzana"
    Then the classify response status is 422
    And the error code is "out_of_scope"
    And no LLM call was made

  Scenario: Low confidence is abstained instead of answered
    Given the classification API is running with a high abstention threshold
    When I classify "leche en polvo descremada para importar a México"
    Then the classify response status is 200
    And the classification status is "abstained" with band "insufficient" and no result
