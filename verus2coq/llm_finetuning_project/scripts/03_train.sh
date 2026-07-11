#!/bin/bash

set -e  # 遇到错误立即退出

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Coq Proof Generation - Training Script${NC}"
echo -e "${GREEN}========================================${NC}"

TRAINING_MODE=${1:-lora}

if [[ "$TRAINING_MODE" != "lora" && "$TRAINING_MODE" != "full" ]]; then
    echo -e "${RED}Error: Invalid training mode '$TRAINING_MODE'${NC}"
    echo "Usage: bash scripts/03_train.sh [lora|full]"
    exit 1
fi

echo -e "${YELLOW}Training mode: $TRAINING_MODE${NC}"

if ! python -c "import llamafactory" 2>/dev/null; then
    echo -e "${RED}Error: LLaMA-Factory not installed${NC}"
    echo "Please install it first:"
    echo "  git clone https://github.com/hiyouga/LLaMA-Factory.git"
    echo "  cd LLaMA-Factory && pip install -e ."
    exit 1
fi

if [[ ! -f "data/processed/train.jsonl" ]]; then
    echo -e "${RED}Error: Training data not found${NC}"
    echo "Please run data preparation first:"
    echo "  python scripts/01_extract_data.py"
    echo "  python scripts/02_prepare_dataset.py"
    exit 1
fi

NUM_GPUS=$(nvidia-smi --list-gpus 2>/dev/null | wc -l)
if [[ $NUM_GPUS -eq 0 ]]; then
    echo -e "${RED}Error: No GPU detected${NC}"
    exit 1
fi

echo -e "${GREEN}Detected $NUM_GPUS GPU(s)${NC}"

if [[ "$TRAINING_MODE" == "lora" ]]; then
    CONFIG_FILE="configs/lora_sft.yaml"
    OUTPUT_DIR="models/checkpoints/lora_qwen2.5_7b"
else
    CONFIG_FILE="configs/full_sft.yaml"
    OUTPUT_DIR="models/checkpoints/full_qwen2.5_7b"
fi

echo -e "${YELLOW}Config file: $CONFIG_FILE${NC}"
echo -e "${YELLOW}Output directory: $OUTPUT_DIR${NC}"

mkdir -p logs/tensorboard
mkdir -p models/checkpoints

export CUDA_VISIBLE_DEVICES=0,1  # 使用两张GPU
export WANDB_DISABLED=true  # 禁用wandb（使用tensorboard）
export TOKENIZERS_PARALLELISM=false

export DATASET_DIR="$PROJECT_ROOT/data/processed"

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}Starting training...${NC}"
echo -e "${GREEN}========================================${NC}"

if [[ "$TRAINING_MODE" == "lora" ]]; then
    torchrun --nproc_per_node=$NUM_GPUS \
        --master_port=29500 \
        -m llamafactory.train \
        "$CONFIG_FILE" \
        --dataset_dir "$DATASET_DIR" \
        2>&1 | tee "logs/train_${TRAINING_MODE}_$(date +%Y%m%d_%H%M%S).log"
else
    deepspeed --num_gpus=$NUM_GPUS \
        --master_port=29500 \
        -m llamafactory.train \
        "$CONFIG_FILE" \
        --dataset_dir "$DATASET_DIR" \
        2>&1 | tee "logs/train_${TRAINING_MODE}_$(date +%Y%m%d_%H%M%S).log"
fi

if [[ $? -eq 0 ]]; then
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}Training completed successfully!${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo -e "${YELLOW}Model saved to: $OUTPUT_DIR${NC}"
    echo -e "${YELLOW}Logs saved to: logs/${NC}"
    echo ""
    echo "Next steps:"
    echo "  1. Check tensorboard: tensorboard --logdir logs/tensorboard"
    echo "  2. Run inference: python scripts/04_inference.py --model-path $OUTPUT_DIR"
    echo "  3. Evaluate: python scripts/05_evaluate.py"
else
    echo -e "${RED}========================================${NC}"
    echo -e "${RED}Training failed!${NC}"
    echo -e "${RED}========================================${NC}"
    echo "Please check the logs for details."
    exit 1
fi
