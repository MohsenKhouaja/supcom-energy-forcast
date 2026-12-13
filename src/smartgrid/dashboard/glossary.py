"""All the plain-English wording shared by the pages: definitions, labels, page introductions and notes.

Text only. Nothing here computes or changes a number.
"""

from __future__ import annotations

import streamlit as st

# key -> (term as shown, definition)
TERMS = {
    "dEa": ("dEa, active energy (kWh)",
            "Energy that does useful work, used during one 15-minute step, in kilowatt-hours."),
    "dEr": ("dEr, reactive energy (kvarh)",
            "Energy that goes back and forth to magnetise motors and transformers without doing useful work, "
            "per 15-minute step, in kilovolt-ampere reactive hours."),
    "P_avg": ("P_avg, average active power (kW)",
              "Average useful power drawn during a 15-minute step, in kilowatts."),
    "S_avg": ("S_avg, average apparent power (kVA)",
              "Average total power (active and reactive combined) during a 15-minute step, in kilovolt-amperes."),
    "Pmax": ("Pmax / Smax, peak power (kW / kVA)",
             "The highest P_avg or S_avg reached in a period, such as one forecast day or one month. "
             "Smax is compared with the subscribed power."),
    "cos_phi": ("cos φ, power factor (0 to 1)",
                "Active energy divided by apparent energy. Close to 1 is good; STEG adds a penalty below 0.90 "
                "and gives a bonus above it."),
    "WAPE": ("WAPE, weighted absolute percentage error (%)",
             "Sum of all forecast errors divided by the sum of all measured values. Lower is better; 0 % is perfect."),
    "MAE": ("MAE, mean absolute error",
            "The average size of a forecast error, in the unit of the quantity forecast. Lower is better."),
    "RMSE": ("RMSE, root mean square error",
             "Like MAE, but large errors count more. Same unit as the quantity; lower is better."),
    "R2": ("R², coefficient of determination (no unit)",
           "How much of the ups and downs the forecast explains. 1 is perfect; 0 is no better than always "
           "predicting the average."),
    "MAPE": ("MAPE, mean absolute percentage error (%)",
             "The average of each error as a percentage of its measured value. On the Financial page it is the "
             "average size of the monthly bill error. Lower is better."),
    "PDE": ("PDE, peak demand error (%)",
            "How far the forecast daily peak is from the measured daily peak, averaged over all forecast days. "
            "PDE-P is for active power, PDE-S for apparent power. Lower is better."),
    "peak_ratio": ("Peak ratio (no unit)",
                   "Average forecast peak of S_avg divided by average measured peak. 1.0 is ideal; below 1.0 "
                   "means peaks are underestimated (peak shrinkage)."),
    "parameters": ("Parameters (count)",
                   "How many values a model learned from the data. Baselines have 0. Fewer means a simpler model."),
    "fit_time": ("Fit time (seconds)",
                 "How long the model took to train. Shorter is cheaper."),
    "predict_time": ("Predict time (seconds)",
                     "How long the model took to produce its forecasts. Shorter is better."),
    "coverage": ("Coverage (%)",
                 "Share of the days in a month that have a usable forecast. Below 95 % the month is flagged as partial."),
    "delta_facture": ("ΔFacture, bill error (TND)",
                      "Bill computed from the forecast consumption minus bill computed from the measured "
                      "consumption. 0 is perfect; positive means the forecast bill is too high."),
    "is_imputed": ("is_imputed, gap-filled reading",
                   "Marks a 15-minute reading that was missing from the meter export and was filled in. "
                   "It is an estimate, not a measurement."),
    "splits": ("Training, validation and test splits",
               "Models learn on training data (to Aug 2024), are compared on validation data (Sep 2024 – May 2025), "
               "and are then reported on test data (Jun 2025 – Feb 2026). Test is descriptive only."),
    "families": ("Model families",
                 "Baseline: a simple rule such as repeating yesterday. Tree / classical ML: Random Forest, XGBoost "
                 "(tree models) and SVR. Recurrent (GRU), convolutional (TCN) and attention (Transformer) are "
                 "three kinds of neural network."),
}

ACRONYMS = [
    ("STEG", "Société Tunisienne de l'Électricité et du Gaz, the Tunisian electricity and gas utility"),
    ("TND", "Tunisian dinar; 1 mill (millime) = 0.001 TND"),
    ("TVA", "taxe sur la valeur ajoutée, value-added tax"),
    ("RTT", "Radiodiffusion-Télévision Tunisienne contribution, a fixed fee on the invoice"),
    ("kW / kWh", "kilowatt (power) / kilowatt-hour (energy)"),
    ("kVA", "kilovolt-ampere (apparent power)"),
    ("kvarh", "kilovolt-ampere reactive hour (reactive energy)"),
    ("ML", "machine learning"),
    ("SVR", "support vector regression"),
    ("XGBoost", "extreme gradient boosting"),
    ("GRU", "gated recurrent unit (recurrent network)"),
    ("TCN", "temporal convolutional network"),
    ("EM_VIRTUAL", "the project's processed 15-minute meter series"),
]

PAGE_INFO = {
    "Monthly view": (
        "Takes one month at a time: how consumption evolved from month to month, what each model forecast for the "
        "chosen month next to what was measured, and which model did best.",
        ["splits", "families", "dEa", "dEr", "P_avg", "S_avg", "cos_phi", "is_imputed", "WAPE", "MAE", "RMSE",
         "PDE", "peak_ratio"],
    ),
    "Compare models": (
        "Lets you choose the period, months, quantity, metric and models, then ranks the models and shows how they "
        "compare month by month and two by two.",
        ["splits", "families", "dEa", "dEr", "P_avg", "S_avg", "WAPE", "MAE", "RMSE", "R2", "PDE", "peak_ratio"],
    ),
    "History": (
        "Shows the electricity actually measured over time, and where the data had gaps that were filled in.",
        ["dEa", "P_avg", "S_avg", "is_imputed"],
    ),
    "Benchmark arena": (
        "Compares the forecasting models: how accurate each one is, whether it catches the peaks, what it costs "
        "to train, and what a single 24-hour forecast looks like next to the measurements.",
        ["splits", "families", "dEa", "dEr", "P_avg", "S_avg", "Pmax", "WAPE", "MAE", "RMSE", "R2", "PDE",
         "peak_ratio", "parameters", "fit_time", "predict_time"],
    ),
    "Financial": (
        "Turns forecast errors into money: the monthly STEG bill computed from each model's forecast, next to the "
        "bill computed from the measured consumption.",
        ["delta_facture", "dEa", "dEr", "cos_phi", "Pmax", "coverage", "MAPE", "splits"],
    ),
    "Alerts": (
        "Lists what deserves attention: months with a poor power factor, forecasts close to the subscribed power, "
        "and days that rely on gap-filled data.",
        ["cos_phi", "dEa", "dEr", "S_avg", "Pmax", "is_imputed", "splits"],
    ),
}

SPLIT_NOTE = ("**Data periods:** training to Aug 2024 · validation Sep 2024 – May 2025 (used to compare models) · "
              "test Jun 2025 – Feb 2026 (**test is descriptive only**, never used to choose a model).")
SPLIT_NAMES = {"val": "Validation", "test": "Test (descriptive only)"}
SPLIT_OPTIONS = {"val": "Validation (Sep 2024 – May 2025)", "test": "Test (Jun 2025 – Feb 2026, descriptive only)"}
SVR_NOTE = "**SVR: exceeded 30-minute budget, no forecast.**"
IMPUTED_LEGEND = ("◆ **Red diamond = imputed data:** the point includes at least one reading that was missing from "
                  "the meter export and was filled in.")

# channel -> (plain title without unit, unit)
CHANNELS = {
    "dEa": ("Active energy per 15-minute step", "kWh"),
    "dEr": ("Reactive energy per 15-minute step", "kvarh"),
    "P_avg": ("Average active power P_avg", "kW"),
    "S_avg": ("Average apparent power S_avg", "kVA"),
}


def channel_title(channel: str) -> str:
    """'S_avg' -> 'Average apparent power S_avg (kVA)'."""
    if channel not in CHANNELS:
        return channel
    title, unit = CHANNELS[channel]
    return f"{title} ({unit})"


def split_name(split: str) -> str:
    return SPLIT_NAMES.get(split, split)


def column(label: str, help_text: str, number_format: str = None):
    """A table column with a plain name and a tooltip. A format is applied only when one is given."""
    if number_format:
        return st.column_config.NumberColumn(label, help=help_text, format=number_format)
    return st.column_config.Column(label, help=help_text)


def showing(*parts: str) -> None:
    """One-line summary of the current selection, drawn above the results."""
    st.markdown("**Showing:** " + " · ".join(p for p in parts if p))


def _definitions(keys) -> str:
    return "\n".join(f"- **{TERMS[k][0]}**: {TERMS[k][1]}" for k in keys)


MODEL_INPUTS = """
**What the deep models read: 11 features at each 15-minute step**

- **dEa, dEr:** active and reactive energy of the step.
- **P_avg, S_avg:** average active and apparent power of the step.
- **Hour (sine and cosine):** time of day written as a circle, so 23:45 sits next to 00:00.
- **Weekday (sine and cosine):** day of the week written the same way.
- **Day of year (sine and cosine):** position in the seasons.
- **Non-working-day flag:** 1 on weekends, public holidays and vacations (reconstructed calendar).

**What the tree models read: 64 features per forecast step**

- **32 lags:** the 4 electrical values at 8 earlier times (now, 15, 30, 45 and 60 minutes, 1, 2 and 7 days before).
- **24 rolling statistics:** mean and spread of the 4 electrical values over the last hour, day and week.
- **7 calendar features of the target time:** hour, weekday and day of year (sine and cosine) and the non-working flag.
- **Horizon step:** which of the 96 future steps is being forecast (1 to 96).

**Window**

- **Input:** 672 steps, the last 7 days (the deep models read all of them).
- **Output:** 96 steps, the next 24 hours, for dEa, dEr, P_avg and S_avg.
"""


def model_inputs() -> None:
    with st.expander("Model inputs"):
        st.markdown(MODEL_INPUTS)


def page_intro(page: str) -> None:
    purpose, keys = PAGE_INFO[page]
    with st.expander("What is on this page"):
        st.markdown(purpose)
        st.markdown(_definitions(keys))


def sidebar_glossary() -> None:
    with st.sidebar.expander("Glossary"):
        st.markdown(_definitions(TERMS))
        st.markdown("**Acronyms**")
        st.markdown("\n".join(f"- **{a}**: {b}" for a, b in ACRONYMS))
