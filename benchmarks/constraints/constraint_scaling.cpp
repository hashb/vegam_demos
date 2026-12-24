// Planning time of vegam::plan() on a UR5e as built-in constraints are added one by one, on paths
// of four lengths, with and without limit enforcement. run.py compares builds of two versions.
//
//   constraint_scaling time    planning time (ms) of each case read from the standard input, for
//                              example "medium 3 11 on": length, path, constraints, enforcement
//   constraint_scaling check   duration, model calls and worst limit ratio of every case
//   constraint_scaling paths   joint positions along every path
//   constraint_scaling motions planned motions every 2 ms, for the cases read as in time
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

// The first `count` constraints.
LinearConstraintPtrs limits(int count) {
  using namespace constraint;
  const Vector rated = robot.effortLimit();
  auto joints = [](double limit) { return Vector(Vector::Constant(6, limit)); };
  auto axes = [](double limit) { return Vector(Vector::Constant(3, kAxis * limit)); };
  LinearConstraintPtrs all{
      std::make_shared<JointVelocity>(Vector(robot.velocityLimit())),
      std::make_shared<JointAcceleration>(joints(kAcceleration)),
      std::make_shared<JointTorque>(torque, Vector(kTorque * rated)),
      std::make_shared<JointJerk>(joints(kJerk)),
      std::make_shared<JointTorqueRate>(JointTorqueRate::InverseDynamics(torque),
                                        Vector(kTorqueRate * rated)),
      std::make_shared<ToolVelocityNorm>(toolVelocity, kToolSpeed),
      std::make_shared<ToolAccelerationNorm>(toolAcceleration, kToolAcceleration),
      std::make_shared<ToolJerkNorm>(toolJerk, kToolJerk),
      std::make_shared<ToolVelocity>(toolVelocity, axes(kToolSpeed)),
      std::make_shared<ToolAcceleration>(toolAcceleration, axes(kToolAcceleration)),
      std::make_shared<ToolJerk>(toolJerk, axes(kToolJerk)),
  };
  all.resize(static_cast<std::size_t>(count));
  return all;
}

// Largest ratio of the motion to its limits, on a dense time grid.
double worstRatio(const Parameterizer& motion, int count) {
  constexpr int kSamples = 20001;
  const Vector times = Vector::LinSpaced(kSamples, 0, motion.duration());
  const Vectors q = motion.eval(times, 0), qd = motion.eval(times, 1), qdd = motion.eval(times, 2),
                qddd = motion.eval(times, 3);
  const Vector rated = robot.effortLimit(), speed = robot.velocityLimit();
  auto peak = [](const Vector& v) { return v.cwiseAbs().maxCoeff(); };
  double worst = 0;
  for (std::size_t i = 0; i < q.size(); ++i) {
    const Vector &p = q[i], &v = qd[i], &a = qdd[i], &j = qddd[i];
    auto rate = [&]() -> Vector {
      constexpr double e = 1e-6;
      return (torque(p + e * v, v + e * a, a + e * j) - torque(p - e * v, v - e * a, a - e * j)) /
             (2 * e);
    };
    const double ratios[kConstraints] = {
        peak(v.cwiseQuotient(speed)),
        peak(a) / kAcceleration,
        count < 3 ? 0 : peak(torque(p, v, a).cwiseQuotient(kTorque * rated)),
        peak(j) / kJerk,
        count < 5 ? 0 : peak(rate().cwiseQuotient(kTorqueRate * rated)),
        count < 6 ? 0 : toolVelocity(p, v).norm() / kToolSpeed,
        count < 7 ? 0 : toolAcceleration(p, v, a).norm() / kToolAcceleration,
        count < 8 ? 0 : toolJerk(p, v, a, j).norm() / kToolJerk,
        count < 9 ? 0 : peak(toolVelocity(p, v)) / (kAxis * kToolSpeed),
        count < 10 ? 0 : peak(toolAcceleration(p, v, a)) / (kAxis * kToolAcceleration),
        count < 11 ? 0 : peak(toolJerk(p, v, a, j)) / (kAxis * kToolJerk),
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

PlanResult planCase(const GeometricPathPtr& path, int count, bool enforce, double& elapsed_ms) {
  const LinearConstraintPtrs constraints = limits(count);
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

void timeCases(const Paths& paths) {
  std::string length, enforcement;
  std::size_t path;
  int count;
  while (std::cin >> length >> path >> count >> enforcement) {
    double elapsed_ms;
    planCase(paths.at(length).at(path), count, enforcement == "on", elapsed_ms);
    std::cout << elapsed_ms << std::endl;
  }
}

void checkCases(const Paths& paths) {
  std::cout << "length,path,constraints,enforcement,duration_s,calls,worst_ratio\n";
  for (const Length& length : kLengths) {
    for (std::size_t p = 0; p < kPaths; ++p) {
      for (int count = 1; count <= kConstraints; ++count) {
        for (const bool enforce : {true, false}) {
          double elapsed_ms;
          const PlanResult result = planCase(paths.at(length.name)[p], count, enforce, elapsed_ms);
          const long used = calls;
          std::cout << length.name << ',' << p << ',' << count << ',' << (enforce ? "on" : "off")
                    << ',' << result.trajectory->duration() << ',' << used << ','
                    << worstRatio(*result.trajectory, count) << '\n';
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
void writeMotions(const Paths& paths) {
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
        planCase(paths.at(length).at(path), count, enforcement == "on", elapsed_ms);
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
  const std::string mode = argc == 2 ? argv[1] : "";
  Paths paths;
  for (const Length& length : kLengths) paths[length.name] = makePaths(length);
  std::cout << std::setprecision(9);
  if (mode == "time") {
    timeCases(paths);
  } else if (mode == "check") {
    checkCases(paths);
  } else if (mode == "paths") {
    writePaths(paths);
  } else if (mode == "motions") {
    writeMotions(paths);
  } else {
    std::cerr << "Usage: constraint_scaling time|check|paths|motions\n";
    return 2;
  }
}
