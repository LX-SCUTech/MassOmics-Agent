# Library matching methods

Each method script exports its original implementation function. Scoring, spectrum parsing,
model loading and result writing are owned once by `../_library_matching.py`. Missing
model dependencies or weights cause an explicit error before matching.
