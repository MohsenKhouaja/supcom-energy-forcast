"""Synthetic-only checks of the deep-learning forecasters and peak diagnostics (no real data)."""

import numpy as np
import pytest

torch = pytest.importorskip("torch")

from smartgrid.models.base import ForecastModel
from smartgrid.models.dl import DL_MODELS, config
from smartgrid.models.dl.forecaster import EarlyStopper, TorchForecaster, WindowGather
from smartgrid.models.dl.networks import PatchTransformerNet, TCNNet, build_network, receptive_field


def make_table(n=1500, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    table = np.empty((n, 11), np.float32)
    for channel in range(4):
        table[:, channel] = np.sin(2*np.pi*t/96+channel)+0.1*rng.standard_normal(n)
    for channel in range(4, 11):
        table[:, channel] = np.cos(2*np.pi*t/(50+channel))
    return table


def test_gather_matches_manual_slices_and_bounds():
    table = make_table()
    gather = WindowGather(table, "cpu")
    origins = gather.check(np.array([671, 800, 1403]))
    x, y = gather.inputs(origins).numpy(), gather.targets(origins).numpy()
    for k, origin in enumerate([671, 800, 1403]):
        assert np.array_equal(x[k], table[origin-671:origin+1])
        assert np.array_equal(y[k], table[origin+1:origin+97, :4])
    for bad in ([670], [1404]):
        with pytest.raises(ValueError):
            gather.check(np.array(bad))


def test_gather_agrees_with_lazy_windows():
    pytest.importorskip("pandas")
    from smartgrid.data.windows import LazyWindows
    table = make_table()
    origins = np.array([671, 900, 1403])
    lazy = LazyWindows(table, origins)
    gather = WindowGather(table, "cpu")
    batch = gather.check(origins)
    for k in range(len(origins)):
        x, y = lazy[k]
        assert np.array_equal(gather.inputs(batch)[k].numpy(), x)
        assert np.array_equal(gather.targets(batch)[k].numpy(), y)


@pytest.mark.parametrize("name", DL_MODELS)
def test_joint_head_shape_and_finiteness(name):
    net = build_network(name).eval()
    assert net.head.out_features == config.HORIZON*config.N_CHANNELS
    with torch.no_grad():
        out = net(torch.randn(3, config.CONTEXT, config.N_FEATURES))
    assert out.shape == (3, 96, 4) and torch.isfinite(out).all()


def test_tcn_is_causal_and_covers_context():
    assert receptive_field(3, 8) >= config.CONTEXT
    with pytest.raises(ValueError):
        TCNNet(blocks=7)  # receptive field 509 < 672
    net = TCNNet(blocks=8).eval()
    x = torch.randn(2, config.CONTEXT, config.N_FEATURES)
    changed = x.clone()
    changed[:, 400:] += 100.0
    with torch.no_grad():
        before, after = net.temporal(x), net.temporal(changed)
    assert torch.equal(before[:, :, :400], after[:, :, :400])
    assert not torch.equal(before[:, :, 400:], after[:, :, 400:])


def test_transformer_patch_layout():
    net = PatchTransformerNet()
    assert net.n_patches == 42
    x = torch.randn(2, config.CONTEXT, config.N_FEATURES)
    patches = net.patches(x)
    assert patches.shape == (2, 42, 16*11)
    assert torch.equal(patches[:, 5], x[:, 80:96].reshape(2, -1))
    with pytest.raises(ValueError):
        PatchTransformerNet(patch=15)


def test_early_stopper():
    stopper = EarlyStopper(patience=2)
    assert stopper.update(1.0, 1) and stopper.update(0.5, 2)
    assert not stopper.update(0.6, 3) and not stopper.should_stop
    assert not stopper.update(0.5, 4) and stopper.should_stop  # ties are not improvements
    assert stopper.best_epoch == 2 and stopper.best == 0.5


def small_fit(name, table, **kwargs):
    model = TorchForecaster(name, table, device="cpu", max_epochs=2, **kwargs)
    result = model.fit(np.arange(671, 1000), np.arange(1000, 1060))
    assert result is None
    return model


@pytest.mark.parametrize("name", DL_MODELS)
def test_tiny_fit_predict_contract(name):
    table = make_table()
    model = small_fit(name, table)
    assert isinstance(model, ForecastModel) and model.name == name and model.n_parameters > 0
    assert len(model.history) == 2 and model.stop_reason == "max_epochs"
    assert model.train_origins_used == len(range(671, 1000, config.TRAIN_ORIGIN_STRIDE))
    prediction = model.predict(np.array([1100, 1200, 1300]))
    assert prediction.shape == (3, 96, 4) and prediction.dtype == np.float64
    assert np.isfinite(prediction).all()


def test_fit_is_deterministic_for_a_fixed_seed():
    table = make_table()
    first = small_fit("TCN", table).predict(np.array([1100, 1300]))
    second = small_fit("TCN", table).predict(np.array([1100, 1300]))
    assert np.array_equal(first, second)


def test_hard_wall_cap_stops_before_any_epoch():
    model = TorchForecaster("TCN", make_table(), device="cpu", wall_cap_seconds=0.0)
    model.fit(np.arange(671, 1000), np.arange(1000, 1060))
    assert model.stop_reason == "time_cap_before_first_validation" and model.history == []
    assert np.isfinite(model.predict(np.array([1100]))).all()


def test_nonfinite_windows_are_nan_and_never_trained_on():
    table = make_table()
    table[700, 1] = np.nan
    model = TorchForecaster("GRU", table, device="cpu", max_epochs=1)
    with pytest.raises(ValueError):
        model.fit(np.arange(671, 900), np.arange(1000, 1060))  # train windows include row 700
    model.fit(np.arange(1372, 1388), np.arange(1388, 1404))
    prediction = model.predict(np.array([800, 1400]))
    assert np.isnan(prediction[0]).all() and np.isfinite(prediction[1]).all()


def test_peak_shrinkage_and_derived_peaks():
    from smartgrid.models.dl.diagnostics import derived_peak, peak_shrinkage
    rng = np.random.default_rng(1)
    true = rng.uniform(1, 10, size=(400, 96))
    assert np.array_equal(derived_peak(true), true.max(axis=1))
    edges = np.quantile(true.max(axis=1), [.25, .5, .75])
    exact = peak_shrinkage(true, true, edges)
    assert exact["ratio"] == pytest.approx(1.0) and exact["share_below_true_pct"] == 0.0
    shrunk = peak_shrinkage(true, 0.8*true, edges)
    assert shrunk["ratio"] == pytest.approx(0.8) and shrunk["share_below_true_pct"] == 100.0
    assert shrunk["quartile_ratios"] == pytest.approx([0.8]*4)
    # Flattened forecast: mean level kept, peak lost -> ratio below one.
    flat = np.repeat(true.mean(axis=1, keepdims=True), 96, axis=1)
    assert peak_shrinkage(true, flat, edges)["ratio"] < 1


def test_prediction_parquet_roundtrip(tmp_path):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    from smartgrid.evaluation.benchmark import write_predictions
    from smartgrid.models.dl.diagnostics import read_predictions
    index = pd.date_range("2024-01-01", periods=400, freq="15min")
    origins = np.array([100, 150, 200])
    truth = np.random.default_rng(2).normal(size=(3, 96, 4))
    prediction = truth+1
    path = write_predictions(tmp_path, "GRU", "val", "run", origins, index, truth, prediction, {"k": "v"})
    got_origins, got_truth, got_prediction = read_predictions(path)
    assert np.array_equal(got_origins, origins)
    assert np.allclose(got_truth, truth) and np.allclose(got_prediction, prediction)


# ---- v2 recipe: cosine schedule, seeds, peak-aware loss, seed selection -------------------

def test_cosine_lr_endpoints_and_monotonic():
    from smartgrid.models.dl.forecaster import cosine_lr
    assert cosine_lr(1e-3, 1e-5, 0.0) == pytest.approx(1e-3)
    assert cosine_lr(1e-3, 1e-5, 1.0) == pytest.approx(1e-5)
    assert cosine_lr(1e-3, 1e-5, 2.0) == pytest.approx(1e-5)  # clamped
    values = [cosine_lr(1e-3, 1e-5, p/10) for p in range(11)]
    assert all(a >= b for a, b in zip(values, values[1:]))


def test_peak_weights_only_touch_top_decile_power_channels():
    from smartgrid.models.dl.forecaster import peak_weights
    target = torch.zeros(1, 96, 4)
    target[0, 0, :] = 5.0          # above every threshold, all four channels
    threshold = torch.tensor([1.0, 2.0])
    weights = peak_weights(target, threshold, 3.0)
    assert weights[0, 0, 2] == 4.0 and weights[0, 0, 3] == 4.0      # P_avg, S_avg: 1 + 3
    assert weights[0, 0, 0] == 1.0 and weights[0, 0, 1] == 1.0      # dEa, dEr unchanged
    assert weights[0, 1:].eq(1.0).all()                             # below threshold: unchanged
    edge = torch.zeros(1, 96, 4)
    edge[0, 3, 2], edge[0, 3, 3] = 1.0, 1.99                        # P at threshold counts, S below does not
    weights = peak_weights(edge, threshold, 3.0)
    assert weights[0, 3, 2] == 4.0 and weights[0, 3, 3] == 1.0


def test_cosine_schedule_decays_to_the_floor():
    model = TorchForecaster("TCN", make_table(), device="cpu", max_epochs=6, schedule="cosine", warmup_steps=1)
    model.fit(np.arange(671, 1000), np.arange(1000, 1060))
    lrs = [row["lr"] for row in model.history]
    assert model.stop_reason == "schedule_complete" and model.schedule_epochs == 6
    assert all(a >= b for a, b in zip(lrs[1:], lrs[2:]))            # monotone after warm-up
    assert lrs[-1] < 0.1*config.MODELS["TCN"]["lr"]


def test_seed_selects_the_run():
    table = make_table()
    runs = {}
    for key, seed in (("a", 1), ("b", 1), ("c", 2)):
        model = TorchForecaster("TCN", table, device="cpu", max_epochs=1, seed=seed)
        model.fit(np.arange(671, 1000), np.arange(1000, 1060))
        runs[key] = model.predict(np.array([1100]))
    assert np.array_equal(runs["a"], runs["b"]) and not np.array_equal(runs["a"], runs["c"])


def test_peak_variant_trains_and_objective_is_weighted():
    model = TorchForecaster("GRU", make_table(), device="cpu", max_epochs=2, peak_weight=3.0)
    model.fit(np.arange(671, 1000), np.arange(1000, 1060))
    assert model.peak_threshold.shape == (2,) and torch.isfinite(model.peak_threshold).all()
    last = model.history[-1]
    assert last["val_loss"] >= last["val_plain_huber"] > 0          # weights are >= 1
    assert np.isfinite(model.predict(np.array([1100]))).all()


def test_seed_selection_and_budget_plan():
    pytest.importorskip("pandas")
    from smartgrid.models.dl.run_v2 import median_seed, plan_seeds
    assert median_seed({1: 3.0, 2: 1.0, 3: 2.0}) == 3               # middle value
    assert median_seed({1: 3.0, 2: 1.0}) == 2                       # even count: lower median
    assert median_seed({7: 5.0}) == 7
    assert median_seed({1: 2.0, 2: 2.0, 3: 2.0}) == 2               # ties broken by seed
    assert plan_seeds({"a": 100, "b": 100}, 3600) == (3, 3)
    assert plan_seeds({"a": 480, "b": 480, "c": 480}, 3600) == (2, 1)
    assert plan_seeds({"a": 2000}, 3600) == (1, 0)
