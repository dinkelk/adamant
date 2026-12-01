#!/usr/bin/env python3

# Unit test for the models a component submodel depends on when an assembly
# is loaded into it: that what a submodel names ahead of time in
# get_assembly_dependencies() is exactly what its set_assembly() then asks
# for with depend_on_model(), that the assembly gathers those models before
# it is loaded into any component, and that a submodel that names nothing
# costs nothing. The fixtures are the test assemblies of the components
# whose submodels take a type from the assembly.
import os
import sys

import database.setup
from models.component import component_submodel
from util import model_loader
from util import pregenerate

COMPONENTS = os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "src", "components"))

# Each fixture: the directory of a test assembly, and whether its components
# are expected to depend on generated models.
FIXTURES = [
    (os.path.join("parameters", "test_grouped", "test_grouped_assembly"), True),
    (os.path.join("parameters", "test", "test_assembly"), True),
    (os.path.join("task_watchdog", "test", "test_assembly"), True),
    (os.path.join("fault_correction", "test", "test_assembly"), True),
    (os.path.join("ccsds_parameter_table_router", "test", "test_assembly"), True),
    (os.path.join("command_sequencer", "test", "test_assembly"), False),
    (os.path.join("simple_command_sequencer", "test", "test_assembly"), True),
    (os.path.join("sequence_store", "test", "test_assembly"), True),
    (os.path.join("product_packetizer", "test", "test_assembly"), False),
]


def check(description, condition):
    if not condition:
        print("FAILED: " + description, file=sys.stderr)
        sys.exit(1)


def load_and_record(assembly_file):
    """
    Load an assembly, and return the model files it gathered from its
    components ahead of time, each time it gathered, and the model files
    its components then depended on, in order.
    """
    gathered = []
    depended_on = []
    events = []
    real_pregenerate_models = pregenerate.pregenerate_models
    real_depend_on_model = component_submodel.depend_on_model

    def pregenerate_models(model_files):
        gathered.append(list(model_files))
        events.append("gathered")
        return real_pregenerate_models(model_files)

    def depend_on_model(self, *args, **kwargs):
        model_file = real_depend_on_model(self, *args, **kwargs)
        depended_on.append(model_file)
        events.append("depended")
        return model_file

    pregenerate.pregenerate_models = pregenerate_models
    component_submodel.depend_on_model = depend_on_model
    try:
        model_loader.load_model(assembly_file)
    finally:
        pregenerate.pregenerate_models = real_pregenerate_models
        component_submodel.depend_on_model = real_depend_on_model
    return gathered, depended_on, events


def run_fixture(directory, expect_dependencies):
    name = os.path.basename(directory)
    assembly_file = os.path.join(directory, name + ".assembly.yaml")
    gathered, depended_on, events = load_and_record(assembly_file)

    check(name + ": the assembly gathers its components' models once", len(gathered) == 1)
    check(
        name + ": the models are gathered before any component depends on one",
        events[0] == "gathered" and "gathered" not in events[1:],
    )
    check(
        name + ": the models named ahead of time are the models depended on",
        sorted(set(gathered[0])) == sorted(set(depended_on)),
    )
    check(
        name + ": every model depended on exists afterward",
        all(os.path.isfile(model_file) for model_file in depended_on),
    )
    print("  " + os.path.relpath(directory, COMPONENTS) + ": " + str(len(set(depended_on))) + " models", file=sys.stderr)
    if expect_dependencies:
        check(name + ": its components depend on generated models", len(depended_on) > 0)
    else:
        check(name + ": its components depend on no generated models", len(depended_on) == 0)


def run_cases():
    check(
        "a submodel names no models unless it overrides get_assembly_dependencies",
        component_submodel.get_assembly_dependencies(None, None) == [],
    )

    # A process started while the models are being pre-generated must not wait
    # for the lock that is held on its behalf, and nothing is generated when
    # pre-generation is turned off.
    missing = os.path.join(os.environ["SESSION_TMP_DIR"], "never_generated.record.yaml")
    for variable in ("PREGENERATING_MODELS", "DISABLE_PREGEN"):
        os.environ[variable] = "True"
        try:
            pregenerate.pregenerate_models([missing])
        finally:
            del os.environ[variable]
        check(variable + " skips pre-generation", not os.path.exists(missing))
    pregenerate.pregenerate_models([])
    pregenerate.pregenerate_models([__file__])
    check(
        "files that exist need no lock",
        not os.path.exists(os.path.join(os.environ["SESSION_TMP_DIR"], "pregenerate_models.lck")),
    )


if __name__ == "__main__":
    # Each fixture's env.py puts its components on the build path, and each
    # case needs a model cache that no earlier load has written to, so every
    # fixture gets a sandbox of its own, created from a target in its
    # directory, and runs without the persistent model cache.
    os.environ.pop("ENABLE_PERSISTENT_MODEL_CACHE", None)
    first = True
    for relative_directory, expect_dependencies in FIXTURES:
        directory = os.path.join(COMPONENTS, relative_directory)
        target = os.path.join(directory, "assembly_dependencies_test")
        session = (target, target, target + ".out")
        environment = database.setup.create_sandbox(*session)[1]
        try:
            if first:
                run_cases()
                first = False
            run_fixture(directory, expect_dependencies)
        finally:
            database.setup.destroy_sandbox(*session, prev_env=environment)
    print("passed.", file=sys.stderr)
