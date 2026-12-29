"""Verify execution of CUDA kernels and TorchVision's detection ops, not just enumeration."""

import argparse

import cv2
import torch
import torchvision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    args = parser.parse_args()
    device = torch.device(args.device)
    print("PyTorch:", torch.__version__)
    print("TorchVision:", torchvision.__version__)
    print("OpenCV:", cv2.__version__)
    print("CUDA runtime:", torch.version.cuda)
    if device.type == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA unavailable; refusing to fall back to CPU")
        print("GPU:", torch.cuda.get_device_name(0))
        print("Compute capability:", torch.cuda.get_device_capability(0))
        print("Compiled architectures:", torch.cuda.get_arch_list())
        free, total = torch.cuda.mem_get_info()
        print(f"Free VRAM: {free / 2**20:.0f}/{total / 2**20:.0f} MiB")
    with torch.inference_mode():
        conv = torch.nn.Conv2d(3, 16, 3, stride=2).to(device)
        y = conv(torch.randn(1, 3, 960, 960, device=device))
        assert torch.isfinite(y).all().item()
        boxes = torch.tensor([[0., 0., 20., 20.], [1., 1., 21., 21.]], device=device)
        scores = torch.tensor([0.9, 0.8], device=device)
        assert torchvision.ops.nms(boxes, scores, 0.5).tolist() == [0]
        if device.type == "cuda":
            torch.cuda.synchronize()
    print("Convolution and TorchVision NMS passed on", device)


if __name__ == "__main__":
    main()
