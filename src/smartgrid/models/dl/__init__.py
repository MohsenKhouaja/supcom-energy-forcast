"""Deep-learning forecasters, one per family. Torch is imported lazily by submodules.

GRU (recurrent), TCN (convolutional), Transformer (attention). Each maps a
scaled window X[672,11] to scaled y[96,4] through one joint linear head, and
implements the shared ForecastModel contract (fit/predict/n_parameters/name).
"""

DL_MODELS = ("GRU", "TCN", "Transformer")
