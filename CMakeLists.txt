cmake_minimum_required(VERSION 3.16)

project(OrderFlow LANGUAGES CXX)

add_executable(OrderFlow
        ml/native/bridge.cpp
        ml/native/mlcore.cpp
        ml/native/mlcore.h
)

target_compile_features(OrderFlow PRIVATE cxx_std_17)

set_target_properties(OrderFlow PROPERTIES
        CXX_EXTENSIONS OFF
)

find_package(OpenMP QUIET COMPONENTS CXX)

if(OpenMP_CXX_FOUND)
    target_link_libraries(OrderFlow PRIVATE OpenMP::OpenMP_CXX)
endif()

if(MINGW)
    target_link_options(OrderFlow PRIVATE -static)

    if(OpenMP_CXX_FOUND)
        target_link_options(OrderFlow PRIVATE -fopenmp)
    endif()
endif()