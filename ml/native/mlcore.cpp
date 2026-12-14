#include "mlcore.h"
#include <stdexcept>
#include <random>
#include <cmath>
#include <algorithm>
#include <iterator>
#include <iomanip>
#include <limits>
#include <fstream>

//  основная функция модели
dTModel createModel(const std::vector<std::size_t>& architecture) {
    if (architecture.size() < 2) {
        throw std::invalid_argument("Architecture must contain at least input and output layers");
    }

    for (std::size_t neurons : architecture) {
        if (neurons == 0) {
            throw std::invalid_argument("Each layer must contain at least one neuron");
        }
    }

    dTModel model;

    std::random_device rd;
    std::mt19937 gen(rd());
    std::uniform_real_distribution<float> dist(-0.076f, 0.076f);

    model.architecture = architecture;

    // Инициализация смещений
    for (std::size_t layer = 1; layer < model.architecture.size(); ++layer) {
        std::vector<float> layerBiases;

        for (std::size_t neuron = 0; neuron < model.architecture[layer]; ++neuron) {
            layerBiases.push_back(dist(gen));
        }

        model.biases.push_back(layerBiases);
    }

    // Инициализация весов
    for (std::size_t layer = 1; layer < model.architecture.size(); ++layer) {
        std::vector<std::vector<float>> layerWeights;
        for (std::size_t neuron = 0; neuron < model.architecture[layer]; ++neuron) {
            std::vector<float> neuronWeights;
            for (std::size_t w = 0; w < model.architecture[layer - 1]; ++w) {
                neuronWeights.push_back(dist(gen));
            }
            layerWeights.push_back(neuronWeights);
        }
        model.weights.push_back(layerWeights);
    }
    return model;
}

float sigmoidActivation(float x) {
    return 1 / (1 + std::exp(-x));
}

// Прямой проход одного нейрона
float neuronForward(
    const std::vector<float>& inputs,
    const std::vector<float>& weights,
    const float bias
) {
    float sum = bias;

    if (inputs.size() != weights.size()) {
        throw std::invalid_argument("Inputs and weights size mismatch");
    }

    for (std::size_t i = 0; i < inputs.size(); ++i) {
        sum += weights[i] * inputs[i];
    }

    return sigmoidActivation(sum);
}

forwardResult forwardPass(
    const std::vector<float>& inputs,
    const dTModel& model
) {
    forwardResult result;
    result.activations.push_back(inputs);

    for (std::size_t layer = 0; layer < model.weights.size(); ++layer) {
        std::vector<float> layerActivations;

        for (std::size_t neuron = 0; neuron < model.architecture[layer + 1]; ++neuron) {
            float activation = neuronForward(
                result.activations[layer],
                model.weights[layer][neuron],
                model.biases[layer][neuron]
            );

            layerActivations.push_back(activation);
        }

        result.activations.push_back(layerActivations);
    }

    return result;
}

float pErrFun(float y) {
    return y * (1 - y);
}

// Подсчёт ошибок классификации
int fpErr(const std::vector<Data>& data, const dTModel& model) {
    int eval_errors = 0;

    for (const Data& sample : data) {
        const auto& inputs = sample.inputs;
        const auto& targets = sample.targets;

        forwardResult fResult = forwardPass(inputs, model);
        const auto& outputs = fResult.activations.back();

        auto it = std::max_element(outputs.begin(), outputs.end());
        size_t predictedClass = std::distance(outputs.begin(), it);

        it = std::max_element(targets.begin(), targets.end());
        size_t targetClass = std::distance(targets.begin(), it);

        if (predictedClass != targetClass) {
            eval_errors++;
        }
    }

    return eval_errors;
}

// Обучение модели
void trainModel(
    dTModel& model,
    const std::vector<Data>& data,
    float lr,
    int epochs,
    const std::function<void(int)>& onEpochComplete
) {
    for (int epoch = 1; epoch <= epochs; ++epoch) {
        for (const Data& sample : data) {
            const auto& inputs = sample.inputs;
            const auto& targets = sample.targets;

            forwardResult fResult = forwardPass(inputs, model);

            // Backpropagation
            std::vector<std::vector<float>> deltas(model.weights.size());

            std::size_t lastLayer = model.weights.size() - 1;
            deltas[lastLayer].resize(model.architecture.back());

            const auto& outputs = fResult.activations.back();

            // Ошибки выходного слоя
            for (std::size_t out = 0; out < outputs.size(); ++out) {
                deltas[lastLayer][out] =
                    (targets[out] - outputs[out]) * pErrFun(outputs[out]);
            }

            // Ошибки скрытых слоёв
            for (size_t layer = lastLayer; layer > 0; --layer) {
                deltas[layer - 1].resize(model.architecture[layer]);

                for (size_t neuron = 0; neuron < model.architecture[layer]; ++neuron) {
                    float sumHLErr = 0.0f;

                    for (size_t nextNeuron = 0;
                         nextNeuron < model.architecture[layer + 1];
                         ++nextNeuron) {
                        sumHLErr += model.weights[layer][nextNeuron][neuron]
                                  * deltas[layer][nextNeuron];
                         }

                    deltas[layer - 1][neuron] =
                        sumHLErr * pErrFun(fResult.activations[layer][neuron]);
                }
            }

            // Обновление весов и смещений
            for (size_t layer = 0; layer < model.weights.size(); ++layer) {
                #pragma omp parallel for num_threads(4) if(model.architecture[layer + 1] >= 128)
                for (size_t neuron = 0; neuron < model.architecture[layer + 1]; ++neuron) {
                    for (size_t w = 0; w < model.weights[layer][neuron].size(); ++w) {
                        model.weights[layer][neuron][w] +=
                            lr * deltas[layer][neuron] * fResult.activations[layer][w];
                    }

                    model.biases[layer][neuron] += lr * deltas[layer][neuron];
                }
            }
        }

        // Статистика обучения
        /*if (epoch % 1000 == 0) {
            int eval_errors = fpErr(data, model);
            std::cout << "Epoch: " << epoch << "\n";
            std::cout << "Errors: " << eval_errors << "\n";

            for (size_t layer = 0; layer < model.weights.size(); ++layer) {
                for (size_t neuron = 0; neuron < model.architecture[layer + 1]; ++neuron) {
                    std::cout << "Layer " << layer
                              << ", Neuron " << neuron << ": ";

                    for (size_t w = 0; w < model.weights[layer][neuron].size(); ++w) {
                        std::cout << "w" << w << " = "
                                  << model.weights[layer][neuron][w] << " ";
                    }

                    std::cout << "bias = "
                              << model.biases[layer][neuron] << "\n";
                }
            }
        }*/

        if (onEpochComplete) {
            onEpochComplete(epoch);
        }
    }
}
void saveModel(const dTModel& model, const std::string& path) {
    //блок проверок
    std::ofstream file(path);
    if (file.is_open()==false) {
        throw std::runtime_error("Cannot open model file: " + path);
    }
    // структура файла
    file<<"MLCORE 1\n";
    file<<model.architecture.size()<<"\n";
    for (std::size_t neurons : model.architecture) {
        file<<neurons<<"\n";
    }
    //вывод весов
    file << std::setprecision(std::numeric_limits<float>::max_digits10);
    for (const auto& layerWeights : model.weights) {
        for (const auto& neuronWeights : layerWeights) {
            for (float weight : neuronWeights) {
                file << weight << " ";
            }
            file << "\n";
        }
    }
    // вывод смещений
    for (const auto&layerBiases: model.biases) {
        for (const auto& bias: layerBiases) {
            file << bias << " ";
        }
        file<<"\n";
    }
    file.flush();
    if (!file) {
        throw std::runtime_error("Cannot write model file: " + path);
    }
}
dTModel loadModel(const std::string& path) {
    //блок проверок
    std::ifstream file(path);
    if (file.is_open()==false) {
        throw std::runtime_error("Cannot open model file: " + path);
    }
    std::string magic;
    int version = 0;
    file >> magic>>version;
    if (!file) {
        throw std::runtime_error("Cannot read model harder: " + path);
    }
    if (magic != "MLCORE") {throw std::runtime_error("No MLCORE file");}
    if (version != 1) {throw std::runtime_error("Invalid MLCORE version");}
    int layerCount = 0;
    file >> layerCount;
    if (!file || layerCount < 2) {
        throw std::runtime_error("Invalid number of layers");
    }
    // запишем вектор в который будут сгружаться слои из файла
    std::vector<std::size_t> architecture;
    for (int layer = 0; layer < layerCount; ++layer) {
        int neurons =0;
        file >> neurons;
        if (!file||neurons<=0)
            {throw std::runtime_error("Error reading architecture");}
        architecture.push_back(static_cast<std::size_t>(neurons));
    }
    dTModel model = createModel(architecture);
    for (auto& layerWeights : model.weights) {
        for (auto& neuronWeights : layerWeights) {
            for (float& weight : neuronWeights) {
                file >> weight;
                if (!file){throw std::runtime_error("Error reading weights: " + path);}
            }
        }
    }
    for (auto&layerBiases: model.biases) {
        for (auto& bias: layerBiases) {
            file >> bias;
            if (!file) {
                throw std::runtime_error("Error reading biases: " + path);
            }
        }
    }
    return model;
}