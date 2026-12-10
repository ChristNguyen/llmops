# Apple GPU inside a Kubernetes pod (experiment)

A separate minikube cluster with the krunkit driver. It does not touch the kind
cluster. Needs `krunkit` (tap `libkrun/krun`) and `vmnet-helper`
(tap `nirs/vmnet-helper`).

```bash
export MINIKUBE_HOME=$HOME/.llmops/minikube KUBECONFIG=$PWD/.kube/gpu.yaml
minikube start -p llmops-gpu --driver krunkit --cpus 4 --memory 8g --disk-size 30g \
  --mount --mount-string "$HOME/.llmops/models:/mnt/models"
kubectl --context llmops-gpu apply -f infrastructure/local-gpu/device-plugin.yaml
kubectl --context llmops-gpu apply -f infrastructure/local-gpu/llama-gpu-pod.yaml
kubectl --context llmops-gpu exec llama-gpu -- llama-server --list-devices
minikube stop -p llmops-gpu   # frees the VM's memory
```

Results: [docs/research/gpu-in-pod.md](../../docs/research/gpu-in-pod.md).
