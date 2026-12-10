"""PyTorch LSTM forecaster with MC-Dropout uncertainty estimation."""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import torch
import torch.nn as nn


@dataclass
class LSTMConfig:
    input_size: int = 10
    hidden_size: int = 64
    num_layers: int = 2
    dropout: float = 0.2
    horizon: int = 6

    def to_dict(self) -> dict[str, int | float]:
        return asdict(self)


class LSTMForecaster(nn.Module):
    """Multi-step sequence-to-vector LSTM forecaster with MC-Dropout head."""

    def __init__(self, config: LSTMConfig) -> None:
        super().__init__()
        self.config = config
        self.lstm = nn.LSTM(
            input_size=config.input_size,
            hidden_size=config.hidden_size,
            num_layers=config.num_layers,
            dropout=config.dropout if config.num_layers > 1 else 0.0,
            batch_first=True,
        )
        self.dropout = nn.Dropout(p=config.dropout)
        self.head = nn.Sequential(
            nn.Linear(config.hidden_size, config.hidden_size // 2),
            nn.ReLU(),
            nn.Dropout(p=config.dropout),
            nn.Linear(config.hidden_size // 2, config.horizon),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        output, _ = self.lstm(x)
        last_step = self.dropout(output[:, -1, :])
        return self.head(last_step)  # type: ignore[no-any-return]

    def predict_mc_dropout(
        self,
        x: torch.Tensor,
        mc_samples: int = 20,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Run stochastic forward passes with dropout active for 90% prediction intervals."""
        was_training = self.training
        self.train()  # Keep dropout layers active during MC sampling
        preds: list[np.ndarray] = []
        with torch.no_grad():
            for _ in range(mc_samples):
                out = self.forward(x).cpu().numpy()
                preds.append(out)
        if not was_training:
            self.eval()

        stacked = np.stack(preds, axis=0)  # (mc_samples, batch, horizon)
        mean = np.mean(stacked, axis=0)
        std = np.std(stacked, axis=0)
        lower = mean - 1.645 * std
        upper = mean + 1.645 * std
        return mean.astype(np.float32), lower.astype(np.float32), upper.astype(np.float32)
