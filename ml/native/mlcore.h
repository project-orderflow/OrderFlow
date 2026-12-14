#pragma once
#include <cstddef>
#include <functional>
#include <string>
#include <vector>

struct Data {
    std::vector<float> inputs;
    std::vector<float> targets;
};
struct forwardResult {
    std::vector<std::vector<float>> activations;
};

struct dTModel {
    std::vector<std::vector<std::vector<float>>> weights;
    std::vector<std::vector<float>> biases;
    std::vector<std::size_t> architecture;
};
dTModel createModel(const std::vector<std::size_t>& architecture);
forwardResult forwardPass(const std::vector<float>& inputs, const dTModel& model);
void trainModel(dTModel& model, const std::vector<Data>& data, float lr, int epochs,
                const std::function<void(int)>& onEpochComplete = {});
void saveModel(const dTModel& model, const std::string& path);
dTModel loadModel(const std::string& path);