import torch
import torch.nn as nn
import torch.nn.functional as F

OBJECT_TYPES_COUNT = 32
OBJECT_EMBEDDING = 16
OBJ_DIM = 9
TOKEN_DIM = 20
ACTION_DIM = 5
D_MODEL = 128


class ResidualMLP(nn.Module):
    def __init__(self, d_model: int, hidden_mult: int = 2):
        super().__init__()
        self.norm = nn.LayerNorm(d_model)
        self.fc1 = nn.Linear(d_model, d_model * hidden_mult)
        self.fc2 = nn.Linear(d_model * hidden_mult, d_model)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.fc2(F.gelu(self.fc1(self.norm(x))))


class ResidualAttention(nn.Module):
    def __init__(self, d_model: int, nhead: int = 8):
        super().__init__()
        self.norm = nn.LayerNorm(d_model)
        self.attn = nn.MultiheadAttention(embed_dim=d_model, num_heads=nhead, batch_first=True)

    def forward(self, x: torch.Tensor, key_padding_mask: torch.Tensor | None = None) -> torch.Tensor:
        h = self.norm(x)
        out, _ = self.attn(h, h, h, key_padding_mask=key_padding_mask, need_weights=False)
        return x + out


class GRN(nn.Module):
    def __init__(self, d_model: int):
        super().__init__()
        self.fc1 = nn.Linear(d_model, d_model)
        self.ctx = nn.Linear(d_model, d_model, bias=False)
        self.fc2 = nn.Linear(d_model, d_model * 2)
        self.norm = nn.LayerNorm(d_model)

    def forward(self, x: torch.Tensor, context: torch.Tensor | None = None) -> torch.Tensor:
        h = self.fc1(x)
        if context is not None:
            h = h + self.ctx(context)
        a, gate = self.fc2(F.elu(h)).chunk(2, dim=-1)
        return self.norm(x + a * torch.sigmoid(gate))


class DiepModel(nn.Module):
    def __init__(self):
        super().__init__()
        self.embed_object = nn.Embedding(OBJECT_TYPES_COUNT, OBJECT_EMBEDDING)
        nn.init.normal_(self.embed_object.weight, mean=0.0, std=1.0)
        self.token_in = nn.Linear(TOKEN_DIM, D_MODEL)
        self.obj_in = nn.Linear(OBJ_DIM + OBJECT_EMBEDDING, D_MODEL)

        self.mlp1 = ResidualMLP(D_MODEL)
        self.attn1 = ResidualAttention(D_MODEL, nhead=8)
        self.token_grn = GRN(D_MODEL)
        self.token_gru = nn.GRUCell(D_MODEL, D_MODEL)
        self.mlp2 = ResidualMLP(D_MODEL)
        self.attn2 = ResidualAttention(D_MODEL, nhead=8)
        self.mlp3 = ResidualMLP(D_MODEL)

        self.out_norm = nn.LayerNorm(D_MODEL)
        self.head = nn.Linear(D_MODEL, ACTION_DIM + 1 + D_MODEL)

    def forward(
        self,
        token_features: torch.Tensor,          # (B, TOKEN_DIM)
        obj_types: torch.Tensor,               # (B, N)
        obj_features: torch.Tensor,            # (B, N, OBJ_DIM)
        pad_mask: torch.Tensor | None = None,  # (B, N)
        memory: torch.Tensor | None = None,    # (B, D_MODEL)
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        assert obj_types.numel() == 0 or (0 <= int(obj_types.min()) and int(obj_types.max()) < OBJECT_TYPES_COUNT)

        self_tok = self.token_in(token_features).unsqueeze(1)
        obj_toks = self.obj_in(torch.cat((obj_features, self.embed_object(obj_types)), dim=-1))
        tokens = torch.cat((self_tok, obj_toks), dim=1)
        full_mask = None if pad_mask is None else F.pad(pad_mask, (1, 0), value=False)

        tokens = self.attn1(self.mlp1(tokens), key_padding_mask=full_mask)

        mem = token_features.new_zeros(token_features.shape[0], D_MODEL) if memory is None else memory
        next_mem = self.token_gru(self.token_grn(tokens[:, 0], context=mem), mem)
        tokens = torch.cat((next_mem.unsqueeze(1), tokens[:, 1:]), dim=1)

        tokens = self.out_norm(self.mlp3(self.attn2(self.mlp2(tokens), key_padding_mask=full_mask)))

        actions, value, ptr_q = self.head(tokens[:, 0]).split((ACTION_DIM, 1, D_MODEL), dim=-1)
        pointers = torch.einsum("bd,bnd->bn", ptr_q, tokens[:, 1:]) / (D_MODEL ** 0.5)
        if pad_mask is not None:
            pointers = pointers.masked_fill(pad_mask, float("-inf"))

        return actions, pointers, value, next_mem
