#include "mlcore.h"

#include <algorithm>
#include <cmath>
#include <iomanip>
#include <iostream>
#include <limits>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

constexpr int classes = 6;

constexpr char weightsFile[] = "mlcore.txt";

int readInt(int lo, int hi) {
    int value;

    if (!(std::cin >> value) || value < lo || value > hi) {
        throw std::runtime_error(
            "Invalid integer in feature stream"
        );
    }

    return value;
}

std::vector<float> readRow(int width) {
    std::vector<float> row(width, 0.0f);

    const int count = readInt(0, width);

    for (int i = 0; i < count; ++i) {
        const int col = readInt(0, width - 1);

        float value;

        if (!(std::cin >> value) || !std::isfinite(value)) {
            throw std::runtime_error(
                "Invalid feature weight"
            );
        }

        row[col] = value;
    }

    return row;
}

void train(int n, int width) {
    const auto hidden =
        static_cast<std::size_t>(readInt(0, 256));

    const int epochs = readInt(1, 1000);
    const int seed = readInt(0, 1000000);

    if (1LL * n * width > 100000000) {
        throw std::runtime_error(
            "Dense training set is too large"
        );
    }

    // Формирование обучающей выборки
    std::vector<Data> samples;
    samples.reserve(n);

    for (int i = 0; i < n; ++i) {
        const int label = readInt(0, classes - 1);

        Data sample{
            readRow(width),
            std::vector<float>(classes, 0.0f)
        };

        sample.targets[label] = 1.0f;

        samples.push_back(std::move(sample));
    }


    // Вызов функции создания модели,
    // базовая архитектура 6000, 32, 6

    std::vector<std::size_t> architecture{
        static_cast<std::size_t>(width)
    };

    if (hidden > 0) {
        architecture.push_back(hidden);
    }

    architecture.push_back(classes);

    auto model = createModel(architecture);



    // Инициализация параметров

    std::mt19937 rng(seed);

    std::uniform_real_distribution<float> init(
        -0.076f, 0.076f
    );

    for (auto& layer : model.biases) {
        for (auto& b : layer) {
            b = init(rng);
        }
    }

    for (auto& layer : model.weights) {
        for (auto& neuron : layer) {
            for (auto& w : neuron) {
                w = init(rng);
            }
        }
    }


    // Обучение модели
    for (int e = 0; e < epochs; ++e) {
        std::shuffle(
            samples.begin(),
            samples.end(),
            rng
        );

        trainModel(model, samples, 0.35f, 1);
    }

    // Сохраним модель

    saveModel(model, weightsFile);

    const auto restored = loadModel(weightsFile);

    if (model.architecture != restored.architecture ||
        model.biases != restored.biases ||
        model.weights != restored.weights) {

        throw std::runtime_error(
            "Saved MLcore weights did not round-trip"
        );
        }
}



void predict(const dTModel& model, int n, int width) {
    //проверим корректность входных значений и архитектуры в целом
    if (model.architecture.front() != static_cast<std::size_t>(width) ||
        model.architecture.back() != classes) {

        throw std::runtime_error(
            "Model dimensions do not match the features"
        );
        }

    //формируем поток вывода для обмена с питоном
    std::ostringstream response;

    response << std::setprecision(
        std::numeric_limits<float>::max_digits10
    );

    //форвард пасс здесь
    for (int i = 0; i < n; ++i) {
        const auto inputs = readRow(width);

        const auto result = forwardPass(inputs, model);

        const auto& scores = result.activations.back();
        // формирование и отправка ответа в питончик
        for (int j = 0; j < classes; ++j) {
            if (!std::isfinite(scores[j])) {
                throw std::runtime_error(
                    "Invalid model score"
                );
            }

            if (j > 0) {
                response << ' ';
            }

            response << scores[j];
        }

        response << '\n';
    }
    std::cout << response.str() << std::flush;
}

// насколько я помню принимает параметры через ps
int main(int argc, char** argv) {
    try {
        std::ios::sync_with_stdio(false);
        std::cin.tie(nullptr);
        if (argc != 2) {
            throw std::runtime_error(
                "Usage: OrderFlow <train|predict|serve>"
            );
        }

        const std::string mode = argv[1];

        if (mode == "train") {
            const int n = readInt(1, 100000);
            const int width = readInt(1, 50000);

            train(n, width);

            return 0;
        }

        if (mode != "predict" && mode != "serve") {
            throw std::runtime_error(
                "Unknown command: " + mode
            );
        }

        const auto model = loadModel(weightsFile);

        do {
            if (mode == "serve") {
                std::cin >> std::ws;

                if (std::cin.eof()) {
                    break;
                }
            }

            const int n = readInt(1, 100000);
            const int width = readInt(1, 50000);

            predict(model, n, width);

        } while (mode == "serve");

        return 0;

    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';

        return 1;
    }
}