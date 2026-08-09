"""Version constants.

REPORT_VERSION   document shape. 0.x while sections are still being added;
                 goes 1.0.0 when the full signal set from docs/report_schema.md
                 is present. Additive changes bump minor after that.
RULESET_VERSION  the rule catalog. Bumps on any rule add, remove, or threshold
                 change - a threshold edit changes what the report says, so it
                 is a version event even though no code shape changed.
FEATURE_SET_VERSION  shape of the extracted feature set. A bump means stored
                 features must be re-extracted rather than rescored.

RULESET_VERSION is 2026.08.0 rather than .1 because only R5 of the five
proposed rules is implemented. The remaining four are absent from the catalog,
not present-and-skipped.
"""

REPORT_VERSION = "0.1.0"
RULESET_VERSION = "2026.08.0"
FEATURE_SET_VERSION = "0.1.0"
