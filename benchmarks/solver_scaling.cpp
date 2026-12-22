#include "timing.hpp"
#include <cstdint>
#include <iomanip>
#include <random>
#include <type_traits>

using namespace vegam;

namespace {
double uni(std::mt19937_64& rng, double a, double b) {
  return a + (b - a) * (static_cast<double>(rng() >> 11) * 0x1.0p-53);
}
}  // namespace

template <class Solver>
void run(const Vectors& points, int intervals, int seed, int rep, const char* method,
         bool enforce, bool conservative) {
  bench::Timer timer;
  auto path = PiecewisePolyPath::cubicSpline(points, Vector::LinSpaced(points.size(), 0, 1),
                                             {BoundaryCond::Clamped, BoundaryCond::Clamped});
  LinearConstraintPtrs constraints{
      std::make_shared<constraint::JointVelocity>(Vector::Constant(6, 2.0)),
      std::make_shared<constraint::JointAcceleration>(Vector::Constant(6, 5.0))};
  if constexpr (std::is_same_v<Solver, algorithm::TOPPRA3>)
    constraints.push_back(std::make_shared<constraint::JointJerk>(Vector::Constant(6, 30.0)));
  PlanOptions options =
      enforce ? (conservative ? conservativePlanOptions() : defaultPlanOptions()) : PlanOptions();
  options.intervals = intervals;
  if (!enforce) options.enforcement.max_iterations = 0;
  Solver solver(path, constraints, options);
  timer.ready = bench::Clock::now();
  if (solver.computePathParameterization() != ReturnCode::OK)
    throw std::runtime_error("Solver failed");
  auto trajectory = solver.makeParameterizer();
  timer.sample(*trajectory, 6);
  if (rep >= 0) {
    auto times = trajectory->cycleTimes(0.002);
    Matrix acc(6, times.size()), vel(6, times.size());
    trajectory->evalColumns(times, 1, vel);
    trajectory->evalColumns(times, 2, acc);
    timer.write(std::to_string(intervals + 1), method, seed, rep, trajectory->duration());
    const double v = vel.cwiseAbs().maxCoeff() / 2.0, a = acc.cwiseAbs().maxCoeff() / 5.0;
    std::cout << ',' << v << ',' << a << ',' << (std::max(v, a) <= 1.01) << '\n';
  }
}

int main(int argc, char** argv) {
  int reps = 3, warmups = 1;
  int pos = 0;
  bool conservative = false;
  for (int i = 1; i < argc; ++i) {
    const std::string arg = argv[i];
    if (arg == "--conservative") {
      conservative = true;
    } else if (arg == "--default") {
      conservative = false;
    } else if (arg == "--preset" && i + 1 < argc) {
      const std::string val = argv[++i];
      if (val == "conservative") conservative = true;
      else if (val == "default") conservative = false;
      else return 2;
    } else if (pos == 0) {
      reps = std::stoi(arg);
      ++pos;
    } else if (pos == 1) {
      warmups = std::stoi(arg);
      ++pos;
    } else {
      return 2;
    }
  }
  if (reps < 1 || warmups < 0) return 2;
  std::cout << std::setprecision(12);
  bench::header(",v_ratio,a_ratio,success");
  for (int n : {50, 100, 200, 400}) {
    for (int seed = 1; seed <= 5; ++seed) {
      std::mt19937_64 rng(static_cast<std::uint64_t>(seed));
      Vectors points;
      for (int i = 0; i < 6; ++i) {
        Vector q(6);
        for (Eigen::Index j = 0; j < 6; ++j) q[j] = uni(rng, -1.0, 1.0);
        points.push_back(q);
      }
      for (int rep = -warmups; rep < reps; ++rep) {
        run<algorithm::TOPPRA>(points, n, seed, rep, "TOPPRA", false, conservative);
        run<algorithm::TOPPRA3>(points, n, seed, rep, "TOPPRA3", false, conservative);
        run<algorithm::TOPPRA3>(points, n, seed, rep, "TOPPRA3 + enforcement", true, conservative);
      }
    }
  }
}
