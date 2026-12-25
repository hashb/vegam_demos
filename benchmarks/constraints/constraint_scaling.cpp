// Planning time of vegam::plan() on a UR5e as built-in constraints are added one by one, on paths
// of four lengths, with and without limit enforcement. run.py compares builds of two versions.
//
//   constraint_scaling [--stepped] time     planning time (ms) of each case read from standard
//                                           input, e.g. "medium 3 11 on"
//   constraint_scaling [--stepped] check    duration, model calls and worst limit ratio of every
//                                           case
//   constraint_scaling [--stepped] paths    joint positions along every path
//   constraint_scaling [--stepped] motions  planned motions every 2 ms, for cases read as in time
//
// With --stepped, all limits except JointTorque scale to 30% on [0, 1/3) and [2/3, 1], and 100%
// on [1/3, 2/3).
#include <algorithm>
#include <chrono>
#include <iomanip>
#include <iostream>
#include <map>
#include <random>
#include <stdexcept>
#include <string>
#include <vegam/all.hpp>

#include "ur5e_model.hpp"

using namespace vegam;

namespace {

struct Length {
  const char* name;
  int waypoints;
  double step;  // largest joint move between waypoints (rad)
};
constexpr Length kLengths[] = {
    {"very-short", 2, 0.1}, {"short", 3, 0.5}, {"medium", 10, 0.5}, {"long", 40, 0.5}};
constexpr int kPaths = 4;         // of each length
constexpr int kConstraints = 11;  // see limits()

constexpr double kAcceleration = 15, kJerk = 150;  // joints (rad/s^2, rad/s^3)
constexpr double kTorque = 0.6, kTorqueRate = 3;   // of the rated torque (and per second)
constexpr double kToolSpeed = 1, kToolAcceleration = 5, kToolJerk = 50;  // norms (m/s ...)
constexpr double kAxis = 0.8;  // limit of each tool axis, relative to that of the norm
constexpr double kStepLowScale = 0.3;
constexpr double kStepStart = 1.0 / 3.0, kStepEnd = 2.0 / 3.0;

Vector stepPositions() {
  return (Vector(6) << 0.0, kStepStart, kStepStart, kStepEnd, kStepEnd, 1.0).finished();
}
Vector stepFactors() {
  return (Vector(6) << kStepLowScale, kStepLowScale, 1.0, 1.0, kStepLowScale, kStepLowScale)
      .finished();
}
double stepScale(double s) { return s >= kStepStart && s < kStepEnd ? 1.0 : kStepLowScale; }

const bench::Ur5e robot;
long calls = 0;  // of the functions below

Vector torque(const Vector& q, const Vector& qd, const Vector& qdd) {
  ++calls;
  return robot.torque(q, qd, qdd);
}
Vector toolVelocity(const Vector& q, const Vector& qd) {
  ++calls;
  return robot.toolMotion<1>(q, &qd);
}
Vector toolAcceleration(const Vector& q, const Vector& qd, const Vector& qdd) {
  ++calls;
  return robot.toolMotion<2>(q, &qd, &qdd);
}
Vector toolJerk(const Vector& q, const Vector& qd, const Vector& qdd, const Vector& qddd) {
  ++calls;
  return robot.toolMotion<3>(q, &qd, &qdd, &qddd);
}

template <typename Constraint, typename Fn>
LinearConstraintPtr makeNormLimit(Fn fn, double limit, bool stepped, const Vector& pos,
                                  const Vector& fac) {
  if (stepped) return std::make_shared<Constraint>(fn, constraint::scaledLimit(limit, pos, fac));
  return std::make_shared<Constraint>(fn, limit);
}

// The first `count` constraints. With `stepped`, every limit except JointTorque drops to 30% on
// the outer thirds of the path.
LinearConstraintPtrs limits(int count, bool stepped) {
  using namespace constraint;
  const Vector rated = robot.effortLimit();
  const Vector pos = stepPositions(), fac = stepFactors();
  auto joints = [](double limit) { return Vector(Vector::Constant(6, limit)); };
  auto axes = [](double limit) { return Vector(Vector::Constant(3, kAxis * limit)); };
  auto vecLimit = [&](const Vector& v) { return stepped ? Limits(v).scaled(pos, fac) : Limits(v); };
  LinearConstraintPtrs all{
      std::make_shared<JointVelocity>(vecLimit(robot.velocityLimit())),
      std::make_shared<JointAcceleration>(vecLimit(joints(kAcceleration))),
      std::make_shared<JointTorque>(torque, Vector(kTorque * rated)),
      std::make_shared<JointJerk>(vecLimit(joints(kJerk))),
      std::make_shared<JointTorqueRate>(JointTorqueRate::InverseDynamics(torque),
                                        vecLimit(kTorqueRate * rated)),
      makeNormLimit<ToolVelocityNorm>(toolVelocity, kToolSpeed, stepped, pos, fac),
      makeNormLimit<ToolAccelerationNorm>(toolAcceleration, kToolAcceleration, stepped, pos, fac),
      makeNormLimit<ToolJerkNorm>(toolJerk, kToolJerk, stepped, pos, fac),
      std::make_shared<ToolVelocity>(toolVelocity, vecLimit(axes(kToolSpeed))),
      std::make_shared<ToolAcceleration>(toolAcceleration, vecLimit(axes(kToolAcceleration))),
      std::make_shared<ToolJerk>(toolJerk, vecLimit(axes(kToolJerk))),
  };
  all.resize(static_cast<std::size_t>(count));
  return all;
}

// Largest ratio of the motion to its limits, on a dense time grid.
double worstRatio(const Parameterizer& motion, int count, bool stepped) {
  constexpr int kSamples = 20001;
  const Vector times = Vector::LinSpaced(kSamples, 0, motion.duration());
  Vector s, sd, sdd, sddd;
  if (stepped) motion.evalPathPosition(times, s, sd, sdd, sddd);
  const Vectors q = motion.eval(times, 0), qd = motion.eval(times, 1), qdd = motion.eval(times, 2),
                qddd = motion.eval(times, 3);
  const Vector rated = robot.effortLimit(), speed = robot.velocityLimit();
  auto peak = [](const Vector& v) { return v.cwiseAbs().maxCoeff(); };
  double worst = 0;
  for (std::size_t i = 0; i < q.size(); ++i) {
    const double scale = stepped ? stepScale(s[static_cast<Eigen::Index>(i)]) : 1.0;
    const Vector &p = q[i], &v = qd[i], &a = qdd[i], &j = qddd[i];
    auto rate = [&]() -> Vector {
      constexpr double e = 1e-6;
      return (torque(p + e * v, v + e * a, a + e * j) - torque(p - e * v, v - e * a, a - e * j)) /
             (2 * e);
    };
    const double ratios[kConstraints] = {
        peak(v.cwiseQuotient(speed)) / scale,
        peak(a) / (scale * kAcceleration),
        count < 3 ? 0 : peak(torque(p, v, a).cwiseQuotient(kTorque * rated)),
        peak(j) / (scale * kJerk),
        count < 5 ? 0 : peak(rate().cwiseQuotient(scale * kTorqueRate * rated)),
        count < 6 ? 0 : toolVelocity(p, v).norm() / (scale * kToolSpeed),
        count < 7 ? 0 : toolAcceleration(p, v, a).norm() / (scale * kToolAcceleration),
        count < 8 ? 0 : toolJerk(p, v, a, j).norm() / (scale * kToolJerk),
        count < 9 ? 0 : peak(toolVelocity(p, v)) / (scale * kAxis * kToolSpeed),
        count < 10 ? 0 : peak(toolAcceleration(p, v, a)) / (scale * kAxis * kToolAcceleration),
        count < 11 ? 0 : peak(toolJerk(p, v, a, j)) / (scale * kAxis * kToolJerk),
    };
    worst = std::max(worst, *std::max_element(ratios, ratios + count));
  }
  return worst;
}

// The same numbers with every standard library.
double uniform(std::mt19937& rng, double low, double high) {
  const double a = rng(), b = rng();
  return low + (high - low) * ((a + b * 0x1p32) * 0x1p-64);
}

// Whether the robot can stand still anywhere on the path.
bool canHold(const GeometricPath& path) {
  const Vector limit = kTorque * robot.effortLimit(), zero = Vector::Zero(6);
  for (const Vector& q : path.eval(Vector::LinSpaced(2001, 0, 1), 0))
    if (!((torque(q, zero, zero).cwiseAbs() - limit).maxCoeff() < 0)) return false;
  return true;
}

// Cubic splines through random waypoints, at most 2.5 rad from zero.
std::vector<GeometricPathPtr> makePaths(const Length& length) {
  std::mt19937 rng(1);
  std::vector<GeometricPathPtr> paths;
  while (static_cast<int>(paths.size()) < kPaths) {
    Vector q(6);
    for (Eigen::Index j = 0; j < 6; ++j) q[j] = uniform(rng, -1.5, 1.5);
    Vectors waypoints{q};
    while (static_cast<int>(waypoints.size()) < length.waypoints) {
      for (Eigen::Index j = 0; j < 6; ++j) {
        const double move = uniform(rng, -length.step, length.step);
        q[j] += std::abs(q[j] + move) > 2.5 ? -move : move;
      }
      waypoints.push_back(q);
    }
    const BoundaryCond ends = paths.size() < 3 ? BoundaryCond::Natural : BoundaryCond::Clamped;
    const auto path = PiecewisePolyPath::cubicSpline(
        waypoints, Vector::LinSpaced(length.waypoints, 0, 1), {ends, ends});
    if (canHold(*path)) paths.push_back(path);
  }
  return paths;
}

using Paths = std::map<std::string, std::vector<GeometricPathPtr>>;

PlanResult planCase(const GeometricPathPtr& path, int count, bool enforce, bool stepped,
                    double& elapsed_ms) {
  const LinearConstraintPtrs constraints = limits(count, stepped);
  PlanOptions options = fastPlanOptions();
  if (!enforce) {
    options.enforcement.enabled = false;
    options.enforcement.grid_refinements = 0;
  }
  calls = 0;
  const auto start = std::chrono::steady_clock::now();
  PlanResult result = plan(path, constraints, options);
  const std::chrono::duration<double, std::milli> elapsed =
      std::chrono::steady_clock::now() - start;
  if (!result.ok()) throw std::runtime_error("Planning failed: " + result.data.message);
  elapsed_ms = elapsed.count();
  return result;
}

void timeCases(const Paths& paths, bool stepped) {
  std::string length, enforcement;
  std::size_t path;
  int count;
  while (std::cin >> length >> path >> count >> enforcement) {
    double elapsed_ms;
    planCase(paths.at(length).at(path), count, enforcement == "on", stepped, elapsed_ms);
    std::cout << elapsed_ms << std::endl;
  }
}

void checkCases(const Paths& paths, bool stepped) {
  std::cout << "length,path,constraints,enforcement,duration_s,calls,worst_ratio\n";
  for (const Length& length : kLengths) {
    for (std::size_t p = 0; p < kPaths; ++p) {
      for (int count = 1; count <= kConstraints; ++count) {
        for (const bool enforce : {true, false}) {
          double elapsed_ms;
          const PlanResult result =
              planCase(paths.at(length.name)[p], count, enforce, stepped, elapsed_ms);
          const long used = calls;
          std::cout << length.name << ',' << p << ',' << count << ',' << (enforce ? "on" : "off")
                    << ',' << result.trajectory->duration() << ',' << used << ','
                    << worstRatio(*result.trajectory, count, stepped) << '\n';
        }
      }
    }
  }
}

void writePaths(const Paths& paths) {
  std::cout << "length,path,waypoint,s,q1,q2,q3,q4,q5,q6\n" << std::setprecision(6);
  for (const Length& length : kLengths) {
    constexpr int kSamples = 400;  // at least 10 between two waypoints, which are among them
    const int intervals = length.waypoints - 1, each = (kSamples + intervals - 1) / intervals;
    const Vector s = Vector::LinSpaced(each * intervals + 1, 0, 1);
    for (std::size_t p = 0; p < kPaths; ++p) {
      const Vectors q = paths.at(length.name)[p]->eval(s, 0);
      for (Eigen::Index i = 0; i < s.size(); ++i) {
        std::cout << length.name << ',' << p << ',' << (i % each == 0) << ',' << s[i];
        for (const double v : q[static_cast<std::size_t>(i)]) std::cout << ',' << v;
        std::cout << '\n';
      }
    }
  }
}

// Position, velocity, acceleration, jerk and model torque at the control rate of the robot.
void writeMotions(const Paths& paths, bool stepped) {
  constexpr double kPeriod = 0.002;  // s
  std::cout << "length,path,constraints,enforcement,t";
  for (const char* name : {"q", "qd", "qdd", "qddd", "tau"})
    for (int j = 1; j <= 6; ++j) std::cout << ',' << name << j;
  std::cout << '\n';
  std::string length, enforcement;
  std::size_t path;
  int count;
  while (std::cin >> length >> path >> count >> enforcement) {
    double elapsed_ms;
    const PlanResult result =
        planCase(paths.at(length).at(path), count, enforcement == "on", stepped, elapsed_ms);
    const Parameterizer& motion = *result.trajectory;
    const auto steps = static_cast<Eigen::Index>(std::ceil(motion.duration() / kPeriod - 1e-9));
    Vector times(steps + 1);
    for (Eigen::Index i = 0; i <= steps; ++i)
      times[i] = std::min(static_cast<double>(i) * kPeriod, motion.duration());
    const Vectors q = motion.eval(times, 0), qd = motion.eval(times, 1),
                  qdd = motion.eval(times, 2), qddd = motion.eval(times, 3);
    for (std::size_t i = 0; i < q.size(); ++i) {
      std::cout << length << ',' << path << ',' << count << ',' << enforcement << ','
                << static_cast<double>(i) * kPeriod;
      for (const Vector& values : {q[i], qd[i], qdd[i], qddd[i], torque(q[i], qd[i], qdd[i])})
        for (const double v : values) std::cout << ',' << v;
      std::cout << '\n';
    }
  }
}

}  // namespace

int main(int argc, char** argv) {
  bool stepped = false;
  std::string mode;
  for (int i = 1; i < argc; ++i) {
    const std::string arg = argv[i];
    if (arg == "--stepped") {
      stepped = true;
    } else if (mode.empty() && !arg.empty() && arg[0] != '-') {
      mode = arg;
    } else {
      mode.clear();
      break;
    }
  }
  if (mode != "time" && mode != "check" && mode != "paths" && mode != "motions") {
    std::cerr << "Usage: constraint_scaling [--stepped] time|check|paths|motions\n";
    return 2;
  }
  Paths paths;
  for (const Length& length : kLengths) paths[length.name] = makePaths(length);
  std::cout << std::setprecision(9);
  if (mode == "time") {
    timeCases(paths, stepped);
  } else if (mode == "check") {
    checkCases(paths, stepped);
  } else if (mode == "paths") {
    writePaths(paths);
  } else {
    writeMotions(paths, stepped);
  }
}
