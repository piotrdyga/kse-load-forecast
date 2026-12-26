"""Sieć neuronowa (PyTorch) z embeddingami kalendarza, opakowana w interfejs scikit-learn.

Dlaczego taka architektura:
- godzina, dzień tygodnia i miesiąc to KATEGORIE, a nie liczby (godzina 23 nie jest „23 razy
  większa” od 1, a 23:00 sąsiaduje z 0:00). Każda kategoria dostaje wyuczony wektor (embedding),
  więc sieć sama odkrywa, które godziny czy miesiące są do siebie podobne,
- cechy liczbowe są standaryzowane (średnia 0, odchylenie 1), bo inaczej zapotrzebowanie
  (~20 000 MW) zdominowałoby zachmurzenie (0–100 %),
- funkcja straty L1, czyli dokładnie nasza metryka (MAE),
- early stopping na ostatnich dniach danych TRENINGOWYCH (chronologicznie), więc wybór liczby
  epok nie korzysta z foldu testowego.

Oparcie w literaturze (szczegóły i ograniczenia w README, sekcja „Why a simple neural network”):
- Pelekis i in. (2023), Sustainable Energy, Grids and Networks, arXiv:2302.12168: przy prognozie
  zapotrzebowania Portugalii na następny dzień prosta sieć MLP z dwiema warstwami ukrytymi zajęła
  2. miejsce na 5 sieci (MAPE 2,02%), przed LSTM, TCN i transformerem TFT (lepsza tylko N-BEATS),
- Guo, Berkhahn (2016), arXiv:1604.06737: embeddingi zmiennych kategorycznych,
- Lago i in. (2021), Applied Energy 293, 116983: dwie warstwy ukryte, Adam, early stopping,
  strojenie TPE (praca dotyczy cen energii, nie zapotrzebowania).
Liczba neuronów (128 i 64) została ustalona ręcznie i przy strojeniu wypadła najlepiej (tuning.py).
"""

import numpy as np
import pandas as pd
import torch
from sklearn.base import BaseEstimator, RegressorMixin
from torch import nn

# kolumna: (liczba kategorii, rozmiar embeddingu, przesunięcie, żeby kategorie zaczynały się od 0)
EMBEDDINGS = {
    "hour": (24, 4, 0),
    "dayofweek": (7, 3, 0),
    "month": (12, 4, 1),  # miesiące 1–12 -> 0–11
}


class _Network(nn.Module):
    def __init__(self, n_numeric: int, hidden: tuple[int, ...], dropout: float, embedded: list[str]):
        super().__init__()
        self.embedded = embedded
        self.embeddings = nn.ModuleList(nn.Embedding(EMBEDDINGS[c][0], EMBEDDINGS[c][1]) for c in embedded)
        layers, width = [], n_numeric + sum(EMBEDDINGS[c][1] for c in embedded)
        for size in hidden:
            layers += [nn.Linear(width, size), nn.ReLU(), nn.Dropout(dropout)]
            width = size
        layers.append(nn.Linear(width, 1))
        self.mlp = nn.Sequential(*layers)

    def forward(self, numeric: torch.Tensor, categorical: torch.Tensor) -> torch.Tensor:
        parts = [emb(categorical[:, i]) for i, emb in enumerate(self.embeddings)] + [numeric]
        return self.mlp(torch.cat(parts, dim=1)).squeeze(1)


class EmbeddingMLPRegressor(BaseEstimator, RegressorMixin):
    """MLP z embeddingami kalendarza. Interfejs fit/predict jak w scikit-learn."""

    def __init__(
        self,
        hidden: tuple[int, ...] = (128, 64),
        dropout: float = 0.1,
        learning_rate: float = 1e-3,
        weight_decay: float = 1e-5,
        batch_size: int = 256,
        max_epochs: int = 200,
        patience: int = 15,
        validation_days: int = 28,
        random_state: int = 42,
    ):
        self.hidden = hidden
        self.dropout = dropout
        self.learning_rate = learning_rate
        self.weight_decay = weight_decay
        self.batch_size = batch_size
        self.max_epochs = max_epochs
        self.patience = patience
        self.validation_days = validation_days
        self.random_state = random_state

    # --- przygotowanie danych ---------------------------------------------------------------
    def _tensors(self, X: pd.DataFrame) -> tuple[torch.Tensor, torch.Tensor]:
        numeric = (X[self.numeric_].to_numpy(dtype=np.float32) - self.mean_) / self.std_
        categorical = np.column_stack([X[c].to_numpy() - EMBEDDINGS[c][2] for c in self.embedded_])
        return torch.from_numpy(numeric.astype(np.float32)), torch.from_numpy(categorical.astype(np.int64))

    # --- trening -----------------------------------------------------------------------------
    def fit(self, X: pd.DataFrame, y: pd.Series):
        torch.manual_seed(self.random_state)
        rng = np.random.default_rng(self.random_state)

        self.embedded_ = [c for c in EMBEDDINGS if c in X.columns]
        self.numeric_ = [c for c in X.columns if c not in self.embedded_]
        # Statystyki standaryzacji tylko z danych treningowych (brak przecieku z testu).
        self.mean_ = X[self.numeric_].mean().to_numpy(dtype=np.float32)
        self.std_ = X[self.numeric_].std().replace(0, 1).to_numpy(dtype=np.float32)
        # Cel też standaryzujemy: sieci uczą się dużo stabilniej na liczbach rzędu 1 niż 20 000.
        self.y_mean_, self.y_std_ = float(y.mean()), float(y.std())
        target = torch.tensor(((y - self.y_mean_) / self.y_std_).to_numpy(), dtype=torch.float32)

        # Walidacja do early stoppingu: ostatnie validation_days dni treningu (w czasie, nie losowo).
        is_val = X.index >= X.index.max() - pd.Timedelta(days=self.validation_days)
        numeric, categorical = self._tensors(X)
        train_idx, val_idx = np.flatnonzero(~is_val), np.flatnonzero(is_val)

        self.network_ = _Network(len(self.numeric_), self.hidden, self.dropout, self.embedded_)
        optimizer = torch.optim.AdamW(
            self.network_.parameters(), lr=self.learning_rate, weight_decay=self.weight_decay
        )
        loss_fn = nn.L1Loss()

        n_batches = max(1, len(train_idx) // self.batch_size)
        best_loss, best_state, epochs_without_improvement = np.inf, None, 0
        for _ in range(self.max_epochs):
            self.network_.train()
            for batch in np.array_split(rng.permutation(train_idx), n_batches):
                optimizer.zero_grad()
                loss = loss_fn(self.network_(numeric[batch], categorical[batch]), target[batch])
                loss.backward()
                optimizer.step()

            self.network_.eval()
            with torch.no_grad():
                val_pred = self.network_(numeric[val_idx], categorical[val_idx])
                val_loss = loss_fn(val_pred, target[val_idx]).item()
            if val_loss < best_loss:
                best_loss, epochs_without_improvement = val_loss, 0
                best_state = {k: v.clone() for k, v in self.network_.state_dict().items()}
            else:
                epochs_without_improvement += 1
                if epochs_without_improvement >= self.patience:
                    break

        self.network_.load_state_dict(best_state)  # wagi z najlepszej epoki, nie z ostatniej
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        self.network_.eval()
        with torch.no_grad():
            pred = self.network_(*self._tensors(X)).numpy()
        return pred * self.y_std_ + self.y_mean_
